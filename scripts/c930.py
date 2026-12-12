#!/usr/bin/env python3
"""Pinned source acquisition followed by offline C930 builds on Ubuntu 22.04."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get('C930_WORK', str(ROOT / 'work'))).expanduser().resolve()
BRANCHES = {'main': 'main', 'single': 'c930-single-core', 'paladin': 'c930-paladin-fastboot'}

def run(args, **kwargs):
    print('+', shlex.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), check=True, **kwargs)

def output(args, **kwargs):
    return subprocess.check_output(list(map(str, args)), text=True, **kwargs).strip()

def fail(message):
    raise SystemExit(message)

def lock():
    return json.loads((ROOT / 'sources.lock.json').read_text())

def source(name):
    entry = lock()['repositories'][name]
    if entry.get('kind') == 'vendored':
        path = (ROOT / entry['path']).resolve()
        if not path.is_relative_to(ROOT): fail('Vendored source escapes repository')
        return path
    return WORK / 'sources' / name

def verify_vendored(name, entry):
    manifest = ROOT / entry['manifest']
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != entry['sha256']:
        fail('Vendored source manifest changed: ' + name)
    for relative, expected in json.loads(manifest.read_text()).items():
        path = (source(name) / relative).resolve()
        if not path.is_relative_to(source(name)) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            fail('Vendored source file changed: ' + str(path))

def doctor():
    release = dict(line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line)
    if release.get('ID', '').strip('"') != 'ubuntu' or release.get('VERSION_ID', '').strip('"') != '22.04':
        fail('Build host must be Ubuntu 22.04 (WSL 2 or VMware).')
    if os.geteuid() == 0:
        fail('Run the build as a regular user.')
    if str(WORK).startswith('/mnt/') or any(ch.isspace() for ch in str(WORK)):
        fail('C930_WORK must be a Linux filesystem path without whitespace.')
    required = ('bash', 'gcc', 'g++', 'make', 'git', 'patch', 'tar', 'xz', 'cpio', 'gawk', 'diffstat', 'chrpath', 'socat', 'wget', 'unzip')
    missing = [name for name in required if not shutil.which(name)]
    for module in ('git', 'yaml', 'jinja2', 'pexpect'):
        if subprocess.run([sys.executable, '-c', 'import ' + module], stderr=subprocess.DEVNULL).returncode:
            missing.append('python3-' + module)
    locales = output(['locale', '-a']).lower()
    if 'en_us.utf8' not in locales and 'en_us.utf-8' not in locales:
        missing.append('en_US.UTF-8 locale')
    if missing:
        fail('Missing base tools: ' + ', '.join(missing) + '. See scripts/install-host-base.sh.')
    WORK.mkdir(parents=True, exist_ok=True)
    virt = subprocess.run(['systemd-detect-virt'], text=True, stdout=subprocess.PIPE, check=False).stdout.strip()
    report = {'host': release, 'virtualization': virt, 'work': str(WORK), 'checked_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'passed': True}
    (WORK / 'host-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print('HOST_OK', virt)

def fetch_repo(name, entry):
    if entry.get('kind') == 'vendored':
        verify_vendored(name, entry)
        return entry
    destination = source(name)
    pins = entry.get('pins', {'main': entry.get('commit')})
    if not destination.exists():
        run(['git', 'init', '--quiet', destination])
    if output(['git', '-C', destination, 'status', '--porcelain']):
        fail('Source has local changes: ' + str(destination))
    for pin in dict.fromkeys(pins.values()):
        if not re.fullmatch('[0-9a-f]{40}', pin or ''):
            fail('Source is not locked to a commit: ' + name)
        if subprocess.run(['git', '-C', destination, 'cat-file', '-e', pin + '^{commit}'], stderr=subprocess.DEVNULL).returncode:
            run(['git', '-C', destination, 'fetch', '--depth', '1', entry['url'], pin])
    pin = pins.get('main', next(iter(pins.values())))
    run(['git', '-C', destination, 'checkout', '--quiet', '--detach', pin])
    return {'commits': pins, 'url': entry['url']}

def fetch(variant, all_packages):
    WORK.mkdir(parents=True, exist_ok=True)
    materialized = {}
    for name, entry in lock()['repositories'].items():
        materialized[name] = fetch_repo(name, entry)
    (WORK / 'materialized-sources.json').write_text(json.dumps(materialized, indent=2) + '\n')
    if all_packages:
        configure(variant)
        bitbake(variant, ['c930-image', 'c930-llvm-native', '--runall=fetch'], online=True)
        print('SOURCE_CACHE_READY: subsequent build commands disable network access')

def configure(variant):
    doctor()
    for name, entry in lock()['repositories'].items():
        if not source(name).is_dir():
            fail('Missing source repository: ' + name + '. Run ./c930 fetch first.')
        if entry.get('kind') == 'vendored':
            verify_vendored(name, entry)
            continue
        expected = entry.get('pins', {}).get(BRANCHES[variant], entry.get('pins', {}).get('main', entry.get('commit')))
        actual = output(['git', '-C', source(name), 'rev-parse', 'HEAD'])
        if name in ('kernel', 'uboot') and actual != expected:
            if output(['git', '-C', source(name), 'status', '--porcelain']):
                fail('Refusing to switch a modified source tree: ' + name)
            run(['git', '-C', source(name), 'checkout', '--quiet', '--detach', expected])
        elif name not in ('kernel', 'uboot') and actual != expected:
            fail('Wrong pinned source revision: ' + name)
    source_cache = WORK / 'openeuler-sources'
    source_cache.mkdir(exist_ok=True)
    meta_link = source_cache / 'yocto-meta-openeuler'
    if not meta_link.exists():
        meta_link.symlink_to(source('openeuler'), target_is_directory=True)
    elif meta_link.resolve() != source('openeuler').resolve():
        fail('Unexpected openEuler metadata directory in source cache')
    build = WORK / ('build-' + variant)
    conf = build / 'conf'
    conf.mkdir(parents=True, exist_ok=True)
    layers = [source('poky') / 'meta', source('openembedded') / 'meta-oe', source('openeuler') / 'meta-openeuler', source('openeuler') / 'bsp/meta-openeuler-bsp', ROOT / 'meta-c930']
    for layer in layers:
        if not (layer / 'conf/layer.conf').is_file():
            fail('Missing layer: ' + str(layer))
    (conf / 'bblayers.conf').write_text('POKY_BBLAYERS_CONF_VERSION = "2"\nBBPATH = "${TOPDIR}"\nBBFILES ?= ""\nBBLAYERS = "' + ' '.join(map(str, layers)) + '"\n')
    jobs = max(1, min(int(os.environ.get('JOBS', '4')), os.cpu_count() or 4))
    local = f'''CONF_VERSION = "2"
MACHINE = "c930-virt"
DISTRO = "c930-openeuler"
C930_VARIANT = "{variant}"
C930_KERNEL_SOURCE = "{source('kernel')}"
C930_UBOOT_SOURCE = "{source('uboot')}"
C930_LLVM_SOURCE = "{source('llvm')}"
C930_OPENSBI_SOURCE = "{source('opensbi')}"
OPENEULER_SP_DIR = "{WORK / 'openeuler-sources'}"
MANIFEST_DIR = "{source('openeuler') / '.oebuild/manifest.yaml'}"
MAPLIST_DIR = "{source('openeuler') / '.oebuild/maplist.yaml'}"
DL_DIR = "{WORK / 'downloads'}"
SSTATE_DIR = "{WORK / 'sstate-local'}"
SSTATE_MIRRORS = ""
TCMODE = "default"
TCMODE-LIBC = "glibc"
TCMODE-CRYPT = "libxcrypt"
GCCVERSION = "12.3%"
GLIBCVERSION = "2.38"
OPENEULER_PREBUILT_TOOLS_ENABLE = "no"
INHERIT:remove = "uninative"
INHERIT += "c930-source-only"
BB_NO_NETWORK = "1"
BB_NUMBER_THREADS = "{jobs}"
PARALLEL_MAKE = "-j{jobs}"
CONNECTIVITY_CHECK_URIS = ""
PACKAGE_CLASSES = "package_ipk"
PREFERRED_PROVIDER_virtual/kernel = "linux-c930"
PREFERRED_PROVIDER_virtual/bootloader = "u-boot-c930"
PREFERRED_PROVIDER_virtual/libc = "glibc"
PREFERRED_PROVIDER_u-boot = "u-boot-c930"
PREFERRED_PROVIDER_opensbi = "opensbi-c930"
PREFERRED_PROVIDER_linux-libc-headers = "linux-libc-headers"
SOURCE_DATE_EPOCH = "1797033600"
BB_DANGLINGAPPENDS_WARNONLY = "1"
'''
    (conf / 'local.conf').write_text(local)
    (conf / 'online.conf').write_text('BB_NO_NETWORK = "0"\n')
    print('CONFIGURED', build)
    return build

def bitbake(variant, args, online=False):
    build = WORK / ('build-' + variant)
    env = os.environ.copy()
    env.update({'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8', 'GOTOOLCHAIN': 'local', 'GOPROXY': 'off', 'GOSUMDB': 'off'})
    flags = ['-R', str(build / 'conf/online.conf')] if online else []
    command = ['bash', '-c', 'set -e; set +u; source "$1/oe-init-build-env" "$2" >/dev/null; shift 2; exec bitbake "$@"', 'c930', str(source('poky')), str(build), *flags, *args]
    run(command, env=env)

def build(variant, target, module=None):
    configure(variant)
    targets = {'all': ['c930-image', 'c930-llvm-native'], 'kernel': ['virtual/kernel'], 'uboot': ['virtual/bootloader'], 'rootfs': ['c930-image'], 'sdk': ['c930-image', '-c', 'populate_sdk'], 'llvm': ['c930-llvm-native'], 'qemu': ['qemu-system-native'], 'modules': ['virtual/kernel', '-c', 'compile', '-f']}
    if target == 'modules' and module:
        # A single kernel subtree is compiled through an explicit recipe task.
        if not re.fullmatch(r'[A-Za-z0-9_./-]+', module) or '..' in Path(module).parts or module.startswith('/'):
            fail('Module must be a relative kernel subtree, e.g. drivers/virtio')
        conf = WORK / ('build-' + variant) / 'conf/module.conf'
        conf.write_text('C930_MODULE_PATH = "' + module + '"\n')
        bitbake(variant, ['-R', str(conf), 'virtual/kernel', '-c', 'c930_module', '-f'])
    else:
        bitbake(variant, targets[target])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('doctor')
    fetch_parser = sub.add_parser('fetch', help='only command allowed to download source packages')
    fetch_parser.add_argument('--all', action='store_true', help='populate the complete image source cache')
    fetch_parser.add_argument('--variant', choices=BRANCHES, default='main')
    configure_parser = sub.add_parser('configure')
    configure_parser.add_argument('--variant', choices=BRANCHES, default='main')
    build_parser = sub.add_parser('build')
    build_parser.add_argument('target', choices=('all', 'kernel', 'uboot', 'rootfs', 'sdk', 'llvm', 'qemu', 'modules'))
    build_parser.add_argument('--variant', choices=BRANCHES, default='main')
    build_parser.add_argument('--module')
    sub.add_parser('sync', add_help=False)
    args, extra = parser.parse_known_args()
    if args.command == 'sync':
        os.execv(sys.executable, [sys.executable, str(ROOT / 'scripts/sync.py'), *extra])
    if extra:
        parser.error('unrecognized arguments: ' + ' '.join(extra))
    if args.command == 'doctor': doctor()
    elif args.command == 'fetch': fetch(args.variant, args.all)
    elif args.command == 'configure': configure(args.variant)
    elif args.command == 'build': build(args.variant, args.target, args.module)

if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode)
