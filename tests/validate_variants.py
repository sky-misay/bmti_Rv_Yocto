#!/usr/bin/env python3
"""Validate kernels using a supplied local openEuler test fixture, without fetching binaries."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True, help='existing local validated bmti_rv build')
    args = parser.parse_args()
    root, fixture = args.project.resolve(), args.fixture.resolve()
    output = root / 'out/boot-validation'
    output.mkdir(parents=True, exist_ok=True)
    qemu = fixture / 'build-qemu/qemu-system-riscv64'
    firmware = fixture / 'out/virt/fw_dynamic.bin'
    rootfs = output / 'fixture.cpio'
    if not rootfs.exists():
        with rootfs.open('wb') as stream:
            subprocess.run(['xz', '-dc', str(fixture / 'out/virt/rootfs.cpio.xz')], stdout=stream, check=True)
    reports = {}
    for name, branch, cpus, compression in (('baseline', None, 4, 'xz'), ('main', 'main', 4, 'zst'), ('single', 'c930-single-core', 1, 'zst'), ('paladin', 'c930-paladin-fastboot', 4, 'none')):
        directory = output / name
        directory.mkdir(exist_ok=True)
        raw = directory / 'rootfs.cpio'
        shutil.copyfile(rootfs, raw)
        with tempfile.TemporaryDirectory(prefix='c930-init-') as temporary:
            stage = Path(temporary)
            text = (fixture / 'platform/rootfs/bmti-init').read_text()
            text = text.replace('" -ge 4', '" -eq ' + str(cpus))
            (stage / 'bmti-init').write_text(text)
            (stage / 'bmti-init').chmod(0o755)
            with raw.open('ab') as stream:
                subprocess.run(['cpio', '-o', '-H', 'newc', '--quiet', '--owner=0:0'], input=b'bmti-init\n', cwd=stage, stdout=stream, check=True)
        compressed = compression != 'none'
        image = directory / ('rootfs.cpio.' + compression) if compressed else raw
        if compression == 'xz':
            with image.open('wb') as stream:
                subprocess.run(['xz', '-1', '--check=crc32', '-c', str(raw)], stdout=stream, check=True)
        elif compression == 'zst':
            subprocess.run(['zstd', '-q', '-1', '--check', '-f', str(raw), '-o', str(image)], check=True)
        kernel = fixture / 'out/virt/Image' if branch is None else root / ('out/kernel-' + branch) / 'arch/riscv/boot/Image'
        command = [str(qemu), '-M', 'virt', '-cpu', 'bmti_rv', '-smp', str(cpus), '-m', '2048M', '-nographic', '-monitor', 'none', '-no-reboot', '-nic', 'none', '-bios', str(firmware), '-kernel', str(kernel), '-initrd', str(image), '-append', 'console=ttyS0 earlycon=sbi rdinit=/bmti-init bmti.autotest=1']
        start = time.monotonic()
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=480)
        seconds = round(time.monotonic() - start, 3)
        log = result.stdout.decode('utf-8', errors='replace')
        (directory / 'direct.log').write_text(log)
        expected = '0' if cpus == 1 else '0-3'
        record = {'passed': result.returncode == 0 and 'BMTI_RV_OPENEULER_VALIDATION_PASS' in log and ('online_cpus=' + expected) in log and 'Kernel panic' not in log, 'seconds': seconds, 'returncode': result.returncode, 'cpus': cpus, 'compressed_initramfs': compressed, 'compression': compression, 'kernel_bytes': kernel.stat().st_size, 'initramfs_bytes': image.stat().st_size, 'scope': 'QEMU TCG; no Paladin or physical board timing claim'}
        (directory / 'direct.json').write_text(json.dumps(record, indent=2) + '\n')
        reports[name] = {'direct': record}
        print(name, 'direct', json.dumps(record), flush=True)
        if not record['passed']: raise SystemExit('Boot failed: ' + str(directory / 'direct.log'))
        if branch:
            ub = 'c930-paladin-fastboot' if name == 'paladin' else 'main'
            command = [sys.executable, str(Path(__file__).with_name('run-via-uboot.py')), '--qemu', str(qemu), '--firmware', str(firmware), '--uboot', str(root / ('out/uboot-' + ub) / 'u-boot.bin'), '--kernel', str(kernel), '--initrd', str(image), '--cpus', str(cpus), '--log', str(directory / 'uboot.log'), '--json', str(directory / 'uboot.json'), '--timeout', '480']
            with (directory / 'uboot-runner.log').open('w') as stream:
                subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=True)
            handoff = json.loads((directory / 'uboot.json').read_text())
            if not handoff['passed'] or not handoff['actual_ranges_do_not_overlap']:
                raise SystemExit('U-Boot handoff failed: ' + str(directory))
            reports[name]['uboot'] = {'passed': handoff['passed'], 'seconds': handoff['elapsed_seconds'], 'returncode': handoff['returncode'], 'fdt_initrd_ranges_passed': handoff['actual_ranges_do_not_overlap']}
            print(name, 'uboot PASS', handoff['elapsed_seconds'], flush=True)
    (output / 'summary.json').write_text(json.dumps(reports, indent=2) + '\n')
    print('ALL_C930_BOOT_VARIANTS_PASS')

if __name__ == '__main__': main()
