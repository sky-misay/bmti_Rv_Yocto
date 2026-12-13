#!/usr/bin/env python3
"""Boot the unmodified developer image with normal init and test its serial console."""
import argparse
import json
import os
from pathlib import Path
import re
import time

import pexpect
from validate_source_image import ROOT, VARIANTS, describe, find_rootfs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=VARIANTS, default='main')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args()
    work = Path(os.getenv('C930_WORK', ROOT / 'work')).resolve()
    deploy = work / ('build-' + args.variant) / 'tmp/deploy/images/c930-virt'
    out = args.output or work / 'validation' / args.variant / 'console'
    out.mkdir(parents=True, exist_ok=True)
    cpus, release, suffix = VARIANTS[args.variant]
    rootfs = find_rootfs(deploy, suffix)
    qemu = work / 'qemu/current/qemu-system-riscv64'
    command = ['-M', 'virt', '-cpu', 'bmti_rv', '-smp', str(cpus), '-m', '2048M',
               '-nographic', '-monitor', 'none', '-no-reboot', '-nic', 'none',
               '-bios', str(deploy / 'fw_dynamic.bin'), '-kernel', str(deploy / 'Image'),
               '-initrd', str(rootfs), '-append', 'console=ttyS0 earlycon=sbi']
    report = dict(variant=args.variant, scope='QEMU TCG, default init and local serial login',
                  rootfs=describe(rootfs.resolve()), passed=False)
    log = out / 'console.log'
    start = time.monotonic()
    with log.open('w') as stream:
        child = pexpect.spawn(str(qemu), command, timeout=args.timeout, encoding='utf-8', codec_errors='replace')
        child.logfile_read = stream
        try:
            child.expect_exact('c930-virt login:')
            report['login_seconds'] = round(time.monotonic() - start, 3)
            child.sendline('root')
            child.expect_exact('# ')
            child.sendline('echo C930_BEGIN; id; uname -r; cat /etc/os-release; '
                           'echo pid1=$(cat /proc/1/comm); echo cpus=$(grep -c ^processor /proc/cpuinfo); echo C930_DONE')
            child.expect(r'\nC930_BEGIN\r*\n([\s\S]+?)\nC930_DONE\r*\n')
            result = child.match.group(1).replace('\r', '')
            report['checks'] = dict(root='uid=0(root)' in result, init='pid1=init' in result,
                                    kernel=release in result, cpu_count=f'cpus={cpus}\n' in result + '\n',
                                    distro='ID=c930-openeuler' in result and 'VERSION_ID=24.03-lts' in result)
            child.expect_exact('# ')
            child.sendline('poweroff')
            child.expect_exact('reboot: Power down')
            child.expect(pexpect.EOF)
            child.close()
            report['checks']['shutdown'] = child.exitstatus == 0
            report['passed'] = all(report['checks'].values())
        except (pexpect.EOF, pexpect.TIMEOUT) as exc:
            report['failure'] = type(exc).__name__
        finally:
            child.close(force=True)
    text = log.read_text().replace('\r', '')
    report['diagnostics'] = [line for line in text.splitlines() if re.search(
        r'No such file|not configured|can.t find device|failed with error|^umount:|Kernel panic', line)]
    (out / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    if not report['passed']:
        raise SystemExit('Console validation failed. See ' + str(log))


if __name__ == '__main__':
    main()
