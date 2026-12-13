#!/usr/bin/env python3
"""Verify U-Boot rejects bad payload CRC with verify=yes and accepts it with verify=no."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import pexpect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--expect-default', choices=('yes', 'no'))
for name in ('qemu', 'firmware', 'uboot', 'mkimage', 'output'):
    parser.add_argument('--' + name, type=Path, required=True)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix='c930-crc-') as temporary:
    path = Path(temporary)
    payload = path / 'payload'
    payload.write_bytes(b'\0' * (1024 * 1024))
    image = path / 'bad-crc.uImage'
    subprocess.run([str(args.mkimage), '-A', 'riscv', '-O', 'linux', '-T', 'kernel', '-C', 'none', '-a', '0x85000000', '-e', '0x85000000', '-n', 'c930-crc-test', '-d', str(payload), str(image)], check=True, stdout=subprocess.DEVNULL)
    data = bytearray(image.read_bytes())
    data[-1] ^= 1
    image.write_bytes(data)
    command = [str(args.qemu), '-M', 'virt', '-cpu', 'bmti_rv', '-smp', '4', '-m', '512M', '-nographic', '-monitor', 'none', '-no-reboot', '-nic', 'none', '-bios', str(args.firmware), '-kernel', str(args.uboot), '-device', 'loader,file=' + str(image) + ',addr=0x84000000,force-raw=on']
    results = {}
    with (args.output / 'checksum.log').open('w') as log:
        child = pexpect.spawn(command[0], command[1:], encoding='utf-8', codec_errors='replace', timeout=60)
        child.logfile_read = log
        child.delaybeforesend = None
        try:
            child.expect('Hit any key to stop autoboot:')
            child.send(' ')
            child.expect('=> ')
            for mode in ('default', 'yes', 'no'):
                marker = 'C930_CRC_' + mode.upper()
                prefix = '' if mode == 'default' else 'setenv verify ' + mode + '; '
                child.sendline(prefix + 'bootm start 0x84000000; echo ' + marker + '=$?')
                child.expect(marker + r'=([0-9]+)\r*\n')
                section = child.before
                results[mode] = {'returncode': int(child.match.group(1)), 'data_crc_rejected': 'Bad Data CRC' in section, 'verification_printed': 'Verifying Checksum' in section}
                child.expect('=> ')
        finally:
            child.close(force=True)
    results['passed'] = results['yes']['returncode'] != 0 and results['yes']['data_crc_rejected'] and results['no']['returncode'] == 0 and not results['no']['verification_printed']
    if args.expect_default:
        results['expected_default'] = args.expect_default
        results['passed'] &= results['default'] == results[args.expect_default]
    (args.output / 'checksum.json').write_text(json.dumps(results, indent=2) + '\n')
    print(json.dumps(results))
    raise SystemExit(0 if results['passed'] else 1)
