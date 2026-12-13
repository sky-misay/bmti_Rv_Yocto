#!/usr/bin/env python3
"""Boot a Yocto C930 deployment through OpenSBI and through OpenSBI + U-Boot.

Set C930_WORK as for ./c930, then run
python3 tests/validate_source_image.py --qemu /path/to/qemu-system-riscv64
The simulator needs the bmti_rv CPU model. No separate root filesystem is used.
"""
# SPDX-License-Identifier: MIT
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
VARIANTS = {
    'main': (4, 'c930-openeuler', 'cpio.zst'),
    'single': (1, 'c930-single-core', 'cpio.zst'),
    'paladin': (4, 'c930-paladin-fastboot', 'cpio'),
}
# Linux passes arguments following -- to PID 1. Run the image's own /bin/sh,
# loader, libc and core utilities against the original, untouched initramfs.
# This checks early userspace, not normal login or startup of every service.
# Keep bootargs within U-Boot's input buffer and free of embedded single quotes.
BOOTARGS = (
    'console=ttyS0 earlycon=sbi panic=1 rdinit=/bin/sh -- -c "'
    'export PATH=/usr/sbin:/usr/bin:/sbin:/bin; mkdir -p /dev /sys /proc; '
    'mount -t devtmpfs devtmpfs /dev; exec </dev/console >/dev/console 2>&1; '
    'echo BMTI_RV_OPENEULER_BOOT; '
    'mount -t sysfs sysfs /sys && mount -t proc proc /proc && cat /etc/os-release && '
    'echo architecture=$(uname -m) && echo kernel_release=$(uname -r) && '
    'echo online_cpus=$(cat /sys/devices/system/cpu/online) && '
    'echo processor_count=$(grep -c ^processor /proc/cpuinfo) && '
    'echo BMTI_RV_OPENEULER_VALIDATION_PASS; poweroff -f"'
)


def describe(path):
    digest = hashlib.sha256()
    with path.open('rb') as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b''):
            digest.update(chunk)
    return dict(name=path.name, bytes=path.stat().st_size, sha256=digest.hexdigest())


def find_rootfs(deploy, suffix):
    for basename in ('c930-image-c930-virt', 'c930-image-c930-virt.rootfs'):
        candidate = deploy / f'{basename}.{suffix}'
        if candidate.is_file():
            return candidate
    matches = {p.resolve() for p in deploy.glob(f'c930-image-*.{suffix}') if p.is_file()}
    if len(matches) != 1:
        raise ValueError(f'Expected one C930 {suffix} image under {deploy}. Specify --rootfs.')
    return matches.pop()


def inspect_serial(path, cpus, kernel_suffix, oe_revision):
    text = path.read_text(errors='replace').replace('\r', '')
    values = dict(re.findall(r'^([A-Za-z_]+)=(.*)$', text, re.MULTILINE))
    keys = ('ID', 'VERSION_ID', 'OEE_REVISION', 'architecture', 'kernel_release',
            'online_cpus', 'processor_count')
    observed = {k: values.get(k, '').strip('"') for k in keys}
    checks = {
        'opensbi': bool(re.search(r'OpenSBI v1\.7\b', text)),
        'harts': bool(re.search(rf'Platform HART Count\s*:\s*{cpus}\b', text)),
        'openeuler': observed['ID'] == 'c930-openeuler' and observed['VERSION_ID'] == '24.03-lts',
        'metadata': observed['OEE_REVISION'] == oe_revision,
        'architecture': observed['architecture'] == 'riscv64',
        'kernel_variant': kernel_suffix in observed['kernel_release'],
        'cpus': observed['online_cpus'] == ('0' if cpus == 1 else '0-3')
                and observed['processor_count'] == str(cpus),
        # The command itself appears in the U-Boot and kernel logs. Only
        # accept standalone lines emitted after PID 1 starts.
        'probe': bool(re.search(r'^BMTI_RV_OPENEULER_BOOT\n[\s\S]*?'
                                r'^BMTI_RV_OPENEULER_VALIDATION_PASS$', text, re.M)),
        'shutdown': 'reboot: Power down' in text,
        'no_panic': 'Kernel panic' not in text,
    }
    return {'observed': observed, 'checks': checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=VARIANTS, default='main')
    parser.add_argument('--qemu', type=Path, default=os.getenv('QEMU_SYSTEM_RISCV64'))
    parser.add_argument('--deploy', type=Path, help='override tmp/deploy/images/c930-virt')
    parser.add_argument('--rootfs', type=Path, help='specific .cpio.zst or .cpio in place of auto-selection')
    parser.add_argument('--output', type=Path, help='directory for serial logs and summary.json')
    parser.add_argument('--timeout', type=int, default=300, help='seconds per boot')
    args = parser.parse_args()
    cpus, kernel_suffix, suffix = VARIANTS[args.variant]
    work = Path(os.environ.get('C930_WORK', ROOT / 'work')).expanduser()
    if args.qemu is None:
        args.qemu = work / 'qemu/current/qemu-system-riscv64'
    deploy = (args.deploy or work / ('build-' + args.variant) / 'tmp/deploy/images/c930-virt').resolve()
    output = (args.output or work / 'validation' / args.variant).resolve()
    runner = ROOT / 'tests/run-via-uboot.py'
    revision = json.loads((ROOT / 'sources.lock.json').read_text())['repositories']['openeuler']['commit']
    try:
        rootfs = args.rootfs or find_rootfs(deploy, suffix)
    except ValueError as error:
        parser.error(str(error))
    files = dict(kernel=deploy / 'Image', firmware=deploy / 'fw_dynamic.bin',
                 uboot=deploy / 'u-boot.bin', rootfs=rootfs.resolve())
    for path in [args.qemu, runner, *files.values()]:
        if not path.is_file():
            parser.error(f'Missing {path}')
    with rootfs.open('rb') as src:
        header = src.read(6)
    if header.startswith(b'\x28\xb5\x2f\xfd'):
        compression = 'zstd'
    elif header in (b'070701', b'070702'):
        compression = 'none'
    else:
        parser.error('Expected raw newc cpio or a Zstandard-compressed cpio')
    if args.variant == 'paladin' and compression != 'none':
        parser.error('The Paladin kernel requires raw cpio')
    output.mkdir(parents=True, exist_ok=True)
    qemu = args.qemu.resolve()
    report = dict(variant=args.variant, cpu='bmti_rv', cpus=cpus, compression=compression,
                  scope='QEMU TCG, unmodified rootfs, rdinit=/bin/sh checks early userspace',
                  files={key: describe(path.resolve()) for key, path in files.items()})
    initrd = files['rootfs']
    direct = [qemu, '-M', 'virt', '-cpu', 'bmti_rv', '-smp', str(cpus), '-m', '2048M',
              '-nographic', '-monitor', 'none', '-no-reboot', '-nic', 'none',
              '-bios', files['firmware'], '-kernel', files['kernel'], '-initrd', initrd,
              '-append', BOOTARGS]
    log = output / 'direct.log'
    start = time.monotonic()
    with log.open('wb') as stream:
        try:
            rc = subprocess.run(direct, stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=args.timeout).returncode
        except subprocess.TimeoutExpired:
            rc = None
    record = inspect_serial(log, cpus, kernel_suffix, revision)
    record.update(seconds=round(time.monotonic() - start, 3), returncode=rc, timed_out=rc is None)
    record['passed'] = rc == 0 and all(record['checks'].values())
    report['direct'] = record
    print('direct', json.dumps(record), flush=True)

    # Keep runner outputs for diagnosis. Do not read stale evidence from a
    # previous attempt if the runner exits before writing its JSON report.
    detail = output / 'uboot.json'
    log = output / 'uboot.log'
    detail.unlink(missing_ok=True)
    log.unlink(missing_ok=True)
    via_uboot = [sys.executable, runner, '--qemu', qemu, '--firmware', files['firmware'],
                 '--kernel', files['kernel'], '--uboot', files['uboot'], '--initrd', initrd,
                 '--cpus', str(cpus), '--bootargs', BOOTARGS, '--append', '',
                 '--log', log, '--json', detail, '--timeout', str(args.timeout)]
    with (output / 'uboot-runner.log').open('wb') as stream:
        rc = subprocess.run(via_uboot, stdout=stream, stderr=subprocess.STDOUT).returncode
    data = json.loads(detail.read_text()) if detail.exists() else {}
    record = inspect_serial(log, cpus, kernel_suffix, revision) if log.exists() else {'checks': {}}
    record['checks']['handoff'] = bool(data.get('passed') and data.get('actual_ranges_do_not_overlap'))
    record.update(seconds=data.get('elapsed_seconds'), returncode=rc, timed_out=data.get('timed_out'))
    record['passed'] = rc == 0 and all(record['checks'].values())
    report['uboot'] = record
    print('uboot', json.dumps(record), flush=True)
    report['passed'] = all(report[name]['passed'] for name in ('direct', 'uboot'))
    (output / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    if not report['passed']:
        raise SystemExit(f'Source image validation failed. See {output}')
    print('C930_SOURCE_IMAGE_BOOT_PASS', output / 'summary.json')


if __name__ == '__main__':
    main()
