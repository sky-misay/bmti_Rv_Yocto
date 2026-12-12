#!/usr/bin/env python3
"""Validate the bmti_rv -> OpenSBI -> U-Boot -> Linux -> openEuler chain."""
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 NoName
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

root = Path(__file__).resolve().parents[2]
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument('--qemu', type=Path, default=Path(os.environ.get('QEMU_SYSTEM_RISCV64', root/'build-qemu/qemu-system-riscv64')))
ap.add_argument('--firmware', type=Path, default=Path(os.environ.get('FIRMWARE', root/'out/images/fw_dynamic.bin')))
ap.add_argument('--uboot', type=Path, default=Path(os.environ.get('UBOOT_IMAGE', root/'out/images/u-boot.bin')))
ap.add_argument('--kernel', type=Path, default=Path(os.environ.get('KERNEL_IMAGE', root/'out/images/Image')))
ap.add_argument('--initrd', type=Path, default=Path(os.environ.get('INITRD_IMAGE', root/'out/images/rootfs.cpio.xz')))
ap.add_argument('--log', type=Path, default=root/'out/logs/via-uboot.log')
ap.add_argument('--json', type=Path, default=root/'out/logs/via-uboot.json')
ap.add_argument('--timeout', type=int, default=300)
ap.add_argument('--append', default=os.environ.get('KERNEL_APPEND', ''))
ap.add_argument('--cpus', type=int, choices=(1, 4), default=4)
ap.add_argument('--bootargs', default='console=ttyS0 earlycon=sbi rdinit=/bmti-init bmti.autotest=1')
args = ap.parse_args()
expected_online = '0' if args.cpus == 1 else '0-3'
for name in ('qemu', 'firmware', 'uboot', 'kernel', 'initrd'):
    path = getattr(args, name).resolve()
    if not path.is_file():
        ap.error(f'{name} is missing: {path}')
    setattr(args, name, path)
args.log = args.log.resolve(); args.json = args.json.resolve()
args.log.parent.mkdir(parents=True, exist_ok=True)
args.json.parent.mkdir(parents=True, exist_ok=True)

dram_base, dram_end = 0x80000000, 0x100000000  # 2 GiB, no host disk is attached.
kernel_addr, initrd_addr = 0x84000000, 0xa0000000
with args.kernel.open('rb') as f:
    header = f.read(64)
if len(header) != 64 or int.from_bytes(header[56:60], 'little') != 0x05435352:
    ap.error('Kernel is not a raw Linux RISC-V Image with the required header')
text_offset = int.from_bytes(header[8:16], 'little')
image_size = int.from_bytes(header[16:24], 'little')
if not image_size:
    ap.error('Kernel header image_size is zero')
kernel_footprint = max(image_size, args.kernel.stat().st_size)
ranges = {'kernel_source': [kernel_addr, kernel_addr + kernel_footprint],
          'initrd_source': [initrd_addr, initrd_addr + args.initrd.stat().st_size],
          'kernel_destination': [dram_base + text_offset, dram_base + text_offset + kernel_footprint],
          'top_reserved_for_uboot_fdt': [dram_end - 64 * 1024 * 1024, dram_end]}
for name, (lo, hi) in ranges.items():
    if not dram_base <= lo < hi <= dram_end:
        ap.error(f'{name} is outside QEMU RAM')
if ranges['kernel_destination'][0] < 0x80200000:
    ap.error('Kernel relocation would overlap the OpenSBI firmware area')
if ranges['kernel_source'][1] > initrd_addr or ranges['kernel_destination'][1] > initrd_addr:
    ap.error('Kernel footprint overlaps the initrd load address')
if ranges['initrd_source'][1] > ranges['top_reserved_for_uboot_fdt'][0]:
    ap.error('initrd overlaps the reserved U-Boot/FDT area')

bootargs = args.bootargs
if args.append:
    if any(c in args.append for c in "\r\n'"):
        ap.error('Extra kernel arguments must not contain newlines or single quotes')
    bootargs += ' ' + args.append
commands = [f"setenv bootargs '{bootargs}'\n",
            'cpu list\n',
            f'booti 0x{kernel_addr:x} 0x{initrd_addr:x}:0x{args.initrd.stat().st_size:x} ${{fdtcontroladdr}}\n']
# AF_UNIX addresses have a small byte limit: keep only this transient socket
# under a short, privately owned directory. Reports remain at requested paths.
qmp_directory = tempfile.TemporaryDirectory(prefix='bmti-qmp-', dir='/tmp')
qmp_path = Path(qmp_directory.name)/'qmp.sock'
fdt_dump_path = args.json.with_suffix('.dtb')
snapshot = {}
dump_thread = None


def parse_fdt(blob):
    if len(blob) < 40:
        raise ValueError('Short FDT snapshot')
    magic, total, offset, strings, _, _, _, _, strings_size, size = struct.unpack('>10I', blob[:40])
    if magic != 0xd00dfeed or total > len(blob) or offset + size > total or strings + strings_size > total:
        raise ValueError('Invalid FDT snapshot header')
    names = blob[strings:strings + strings_size]
    pos, stack, chosen = offset, [], {}
    while pos < offset + size:
        tag = int.from_bytes(blob[pos:pos+4], 'big'); pos += 4
        if tag == 1:
            end = blob.index(b'\0', pos)
            stack.append(blob[pos:end].decode()); pos = (end + 4) & ~3
        elif tag == 2:
            stack.pop()
        elif tag == 3:
            length, nameoff = struct.unpack('>II', blob[pos:pos+8]); pos += 8
            name = names[nameoff:names.index(b'\0', nameoff)].decode()
            value = blob[pos:pos+length]; pos = (pos + length + 3) & ~3
            if '/' + '/'.join(x for x in stack if x) == '/chosen':
                if name in ('linux,initrd-start', 'linux,initrd-end'):
                    chosen[name] = int.from_bytes(value, 'big')
                elif name == 'bootargs':
                    chosen[name] = value.rstrip(b'\0').decode(errors='replace')
        elif tag == 4:
            pass
        elif tag == 9:
            break
        else:
            raise ValueError(f'Unexpected FDT token {tag}')
    if not {'linux,initrd-start', 'linux,initrd-end'} <= chosen.keys():
        raise ValueError('The Linux handoff FDT lacks initrd /chosen properties')
    return total, chosen


def dump_handoff_fdt(address):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5); sock.connect(str(qmp_path))
            stream = sock.makefile('rwb', buffering=0)
            json.loads(stream.readline())
            def execute(command, arguments, ident):
                stream.write((json.dumps(dict(execute=command, arguments=arguments, id=ident))+'\n').encode())
                while True:
                    reply = json.loads(stream.readline())
                    if reply.get('id') == ident:
                        if 'error' in reply: raise RuntimeError(reply['error'])
                        return reply['return']
            execute('qmp_capabilities', {}, 'caps')
            # U-Boot may grow the tree after printing its initial end address.
            # Read the final FDT header at handoff, then fetch exactly totalsize.
            def read_ram(size, ident):
                if address < dram_base or address + size > dram_end:
                    raise ValueError('FDT outside guest RAM')
                hmp = f'pmemsave 0x{address:x} 0x{size:x} ' + json.dumps(str(fdt_dump_path))
                response = execute('human-monitor-command', {'command-line': hmp}, ident)
                if response:
                    raise RuntimeError(response)
                data = fdt_dump_path.read_bytes()
                if len(data) != size:
                    raise ValueError('Truncated QMP memory read')
                return data
            header_bytes = read_ram(40, 'header')
            magic, length = struct.unpack('>II', header_bytes[:8])
            if magic != 0xd00dfeed or not 40 <= length <= 2*1024*1024:
                raise ValueError('Invalid handoff FDT magic or totalsize')
            blob = read_ram(length, 'snapshot')
        total, chosen = parse_fdt(blob)
        if total != length or chosen['linux,initrd-end'] - chosen['linux,initrd-start'] != args.initrd.stat().st_size:
            raise ValueError('FDT or initrd size mismatch at handoff')
        if not all(word in chosen.get('bootargs','').split() for word in bootargs.split()):
            raise ValueError('Unexpected boot arguments in final device tree')
        snapshot.update(path=str(fdt_dump_path), physical_base=address, total_size=total,
                        chosen=chosen, sha256=hashlib.sha256(blob).hexdigest(), captured=True)
    except Exception as error:
        snapshot.update(captured=False, error=str(error))


cmd = [str(args.qemu), '-M', 'virt', '-cpu', 'bmti_rv', '-smp', str(args.cpus), '-m', '2048M',
       '-nographic', '-monitor', 'none', '-no-reboot', '-bios', str(args.firmware),
       '-kernel', str(args.uboot),
       '-device', f'loader,file={args.kernel},addr=0x{kernel_addr:x},force-raw=on',
       '-device', f'loader,file={args.initrd},addr=0x{initrd_addr:x},force-raw=on',
       '-netdev', 'user,id=net0', '-device', 'virtio-net-device,netdev=net0',
       '-qmp', f'unix:{qmp_path},server=on,wait=off']
result = {'command': cmd, 'uboot_commands': commands, 'bootargs': bootargs,
          'memory_ranges': {k: [f'0x{x:x}' for x in v] for k, v in ranges.items()},
          'files': {}, 'timeout_seconds': args.timeout, 'serial_log': str(args.log)}
for name in ('firmware', 'uboot', 'kernel', 'initrd'):
    path = getattr(args, name); digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            digest.update(block)
    result['files'][name] = {'path': str(path), 'bytes': path.stat().st_size, 'sha256': digest.hexdigest()}

try:
    process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, bufsize=0, cwd=args.log.parent)
except BaseException:
    qmp_directory.cleanup()
    raise
selector = selectors.DefaultSelector()
selector.register(process.stdout, selectors.EVENT_READ)
data = bytearray(); stop_sent = False; command_index = prompts = 0
start = time.monotonic(); expired = False
try:
    with args.log.open('wb') as log:
        while time.monotonic() - start < args.timeout:
            if selector.select(.25):
                block = os.read(process.stdout.fileno(), 65536)
                if block:
                    data.extend(block); log.write(block); log.flush()
                    sys.stdout.buffer.write(block); sys.stdout.buffer.flush()
            text = data.decode(errors='replace')
            if dump_thread is None and 'Starting kernel ...' in text:
                match = re.search(r'(?:Loading Device Tree to|Using Device Tree in place at)\s+([0-9a-f]+),\s*end\s+([0-9a-f]+)', text, re.I)
                if match:
                    lo, hi = (int(x, 16) for x in match.groups())
                    dump_thread = threading.Thread(target=dump_handoff_fdt, args=(lo,), daemon=True)
                    dump_thread.start()
            if not stop_sent and 'Hit any key to stop autoboot:' in text:
                process.stdin.write(b' '); process.stdin.flush(); stop_sent = True
            prompt_count = len(re.findall(r'(?:^|[\r\n])=> ', text))
            if prompt_count > prompts and command_index < len(commands):
                process.stdin.write(commands[command_index].encode())
                process.stdin.flush(); prompts = prompt_count; command_index += 1
            if process.poll() is not None:
                tail = process.stdout.read()
                if tail:
                    data.extend(tail); log.write(tail)
                    sys.stdout.buffer.write(tail); sys.stdout.buffer.flush()
                break
        else:
            expired = True
finally:
    if process.poll() is None:
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)
    if dump_thread is not None:
        dump_thread.join(timeout=6)
    qmp_directory.cleanup()

text = data.decode(errors='replace')
actual_ranges = {}
if snapshot.get('captured'):
    chosen = snapshot['chosen']
    actual_ranges['ramdisk'] = [chosen['linux,initrd-start'], chosen['linux,initrd-end']]
    actual_ranges['fdt'] = [snapshot['physical_base'], snapshot['physical_base'] + snapshot['total_size']]
result['handoff_fdt_snapshot'] = snapshot
for name, pattern in (
    ('ramdisk', r'Loading Ramdisk to\s+([0-9a-f]+),\s*end\s+([0-9a-f]+)'),
    ('fdt', r'(?:Loading Device Tree to|Using Device Tree in place at)\s+([0-9a-f]+),\s*end\s+([0-9a-f]+)')):
    matches = re.findall(pattern, text, re.I)
    if matches and name not in actual_ranges:
        actual_ranges[name] = [int(x, 16) for x in matches[-1]]
if 'ramdisk' not in actual_ranges:
    matches = re.findall(r'RAMDISK:\s+\[mem\s+(0x[0-9a-f]+)-(0x[0-9a-f]+)\]', text, re.I)
    if matches:
        actual_ranges['ramdisk'] = [int(matches[-1][0], 16), int(matches[-1][1], 16) + 1]
range_safety = len(actual_ranges) == 2 and snapshot.get('captured', False)
if range_safety:
    all_ranges = [ranges['kernel_destination'], [dram_base, dram_base + max(0x60000, args.firmware.stat().st_size)],
                  actual_ranges['ramdisk'], actual_ranges['fdt']]
    range_safety = all(dram_base <= lo < hi <= dram_end for lo, hi in all_ranges)
    for i, (lo, hi) in enumerate(all_ranges):
        for other_lo, other_hi in all_ranges[i+1:]:
            range_safety = range_safety and (hi <= other_lo or other_hi <= lo)
result['actual_boot_ranges'] = {k: [f'0x{x:x}' for x in v] for k, v in actual_ranges.items()}
result['actual_ranges_do_not_overlap'] = range_safety
result.update(returncode=process.returncode, timed_out=expired,
              elapsed_seconds=round(time.monotonic()-start, 2),
              commands_sent=command_index,
              opensbi=bool(re.search(r'OpenSBI v1\.7', text)),
              firmware_harts=bool(re.search(r'Platform HART Count\s*:\s*' + str(args.cpus) + r'\b', text)),
              uboot=bool(re.search(r'U-Boot 2024\.10', text)),
              uboot_cpu_count=len(re.findall(r'^\s*\d+:\s+cpu@\d+', text, re.M)),
              linux_started='Starting kernel ...' in text,
              openeuler_marker='BMTI_RV_OPENEULER_BOOT' in text,
              os_release_openeuler=bool(re.search(r'(?im)^(?:NAME|ID|PRETTY_NAME)=.*openeuler', text)),
              linux_online_cpus_expected=('online_cpus=' + expected_online) in text,
              user_tests_passed='BMTI_RV_OPENEULER_VALIDATION_PASS' in text,
              validation_failed='BMTI_RV_OPENEULER_VALIDATION_FAIL' in text,
              kernel_panic='Kernel panic' in text)
result['passed'] = (not expired and process.returncode == 0 and result['opensbi'] and
    result['firmware_harts'] and result['uboot'] and result['uboot_cpu_count'] == args.cpus and
    result['linux_started'] and result['openeuler_marker'] and result['os_release_openeuler'] and
    result['linux_online_cpus_expected'] and result['user_tests_passed'] and
    not result['validation_failed'] and not result['kernel_panic'] and range_safety)
args.json.write_text(json.dumps(result, indent=2) + '\n')
print('\nBMTI_RV_VIA_UBOOT_RESULT ' + json.dumps(result), flush=True)
raise SystemExit(0 if result['passed'] else 1)
