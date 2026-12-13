#!/usr/bin/env python3
"""Pinned source acquisition followed by offline C930 builds on Ubuntu 22.04."""
import argparse
import fcntl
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
    required = ('bash', 'gcc', 'g++', 'make', 'git', 'patch', 'tar', 'xz', 'zstd', 'lz4c', 'cpio', 'gawk', 'diffstat', 'chrpath', 'socat', 'wget', 'unzip')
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
    if Path('/.dockerenv').exists():
        virt = 'docker'
    elif shutil.which('systemd-detect-virt'):
        virt = subprocess.run(['systemd-detect-virt'], text=True, stdout=subprocess.PIPE, check=False).stdout.strip()
    else:
        virt = 'unknown'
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

def llvm(action):
    # Share the standalone source build and its CMake cache across all images.
    env = os.environ.copy()
    env.setdefault('LLVM_WORK', str((WORK / 'llvm').resolve()))
    package = json.loads((source('llvm') / 'sources.lock.json').read_text())
    env.setdefault('LLVM_ARCHIVE', str(WORK / 'downloads' / package['archive']))
    run(['bash', source('llvm') / 'build.sh', action], env=env)

def fetch(variant, all_packages):
    WORK.mkdir(parents=True, exist_ok=True)
    materialized = {}
    for name, entry in lock()['repositories'].items():
        materialized[name] = fetch_repo(name, entry)
    (WORK / 'materialized-sources.json').write_text(json.dumps(materialized, indent=2) + '\n')
    if all_packages:
        llvm('fetch')
        configure(variant)
        targets = ['c930-image', 'u-boot-c930', 'opensbi-c930']
        bitbake(variant, [*targets, '--runall=fetch'], online=True)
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
    # BitBake runs multiple recipes at once, each with its own make job pool.
    tasks = max(1, min(int(os.environ.get('C930_TASKS', '4')), jobs))
    local = f'''CONF_VERSION = "2"
MACHINE = "c930-virt"
DISTRO = "c930-openeuler"
C930_VARIANT = "{variant}"
C930_KERNEL_SOURCE = "{source('kernel')}"
C930_UBOOT_SOURCE = "{source('uboot')}"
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
OPENEULER_NATIVESDK_SYSROOT = ""
EXTERNAL_TOOLCHAIN = ""
INHERIT:remove = "uninative"
INHERIT += "c930-source-only"
BB_NO_NETWORK = "1"
BB_NUMBER_THREADS = "{tasks}"
PARALLEL_MAKE = "-j{jobs}"
CONNECTIVITY_CHECK_URIS = ""
PACKAGE_CLASSES = "package_ipk"
PREFERRED_PROVIDER_virtual/kernel = "linux-c930"
PREFERRED_PROVIDER_virtual/bootloader = "u-boot-c930"
PREFERRED_PROVIDER_virtual/libc = "glibc"
PREFERRED_PROVIDER_u-boot = "u-boot-c930"
PREFERRED_PROVIDER_opensbi = "opensbi-c930"
PREFERRED_PROVIDER_python3-native = "python3-native"
PREFERRED_VERSION_python3-native = "3.10.9"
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
    targets = {'all': ['c930-image', 'u-boot-c930', 'opensbi-c930'],
               'kernel': ['virtual/kernel'], 'uboot': ['virtual/bootloader'],
               'rootfs': ['c930-image'],
               'opensbi': ['opensbi-c930'],
               'modules': ['virtual/kernel', '-c', 'compile_kernelmodules', '-f']}
    if module and target != 'modules':
        fail('--module applies only to build modules')
    if target == 'modules' and module:
        # A single kernel subtree is compiled through an explicit recipe task.
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*', module):
            fail('Module must be a relative kernel subtree, e.g. net/8021q')
        subtree = (source('kernel') / module).resolve()
        if not subtree.is_relative_to(source('kernel').resolve()) or not (subtree / 'Makefile').is_file():
            fail('Missing kernel module subtree: ' + module)
        conf = WORK / ('build-' + variant) / 'conf/module.conf'
        conf.write_text('C930_MODULE_PATH = "' + module + '"\n')
        bitbake(variant, ['-R', str(conf), 'virtual/kernel', '-c', 'c930_module', '-f'])
    elif target not in ('llvm', 'qemu', 'sdk'):
        bitbake(variant, targets[target])
    if target in ('all', 'qemu'):
        run(['bash', ROOT / 'scripts/build-qemu.sh'], env=dict(os.environ, C930_WORK=str(WORK)))
    if target in ('all', 'llvm'):
        llvm('all')
        llvm('test')
    if target in ('all', 'sdk'):
        # A cached image may not have staged the development headers yet.
        bitbake(variant, ['gcc-cross-riscv64', 'binutils-cross-riscv64', 'glibc',
                          'libgcc', 'gcc-runtime', 'linux-libc-headers', '-c', 'populate_sysroot'])
        bitbake(variant, ['build-sysroots'])
        run(['bash', ROOT / 'scripts/local-sdk.sh', variant], env=dict(os.environ, C930_WORK=str(WORK)))

def main():
    os.environ.setdefault('C930_HOST_WORK', str((WORK / 'host-runtime').resolve()))
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('doctor')
    setup_parser = sub.add_parser('setup', help='prepare source-built host tools and the image source cache')
    setup_parser.add_argument('--base-tools', action='store_true', help='install only the basic Ubuntu bootstrap tools')
    setup_parser.add_argument('--activate', action='store_true', help='install the source-built Docker service')
    host_parser = sub.add_parser('host', help='source Docker and zsh build control')
    host_parser.add_argument('action', choices=('fetch', 'build'))
    host_parser.add_argument('component', nargs='?', choices=('all', 'go', 'libseccomp', 'docker', 'zsh'), default='all')
    fetch_parser = sub.add_parser('fetch', help='only command allowed to download source packages')
    fetch_parser.add_argument('--all', action='store_true', help='populate the complete image source cache')
    fetch_parser.add_argument('--variant', choices=BRANCHES, default='main')
    configure_parser = sub.add_parser('configure')
    configure_parser.add_argument('--variant', choices=BRANCHES, default='main')
    build_parser = sub.add_parser('build')
    build_parser.add_argument('target', choices=('all', 'kernel', 'uboot', 'opensbi', 'rootfs', 'sdk', 'llvm', 'qemu', 'modules'))
    build_parser.add_argument('--variant', choices=BRANCHES, default='main')
    build_parser.add_argument('--module')
    sub.add_parser('sync', add_help=False)
    args, extra = parser.parse_known_args()
    if args.command == 'sync':
        os.execv(sys.executable, [sys.executable, str(ROOT / 'scripts/sync.py'), *extra])
    if extra:
        parser.error('unrecognized arguments: ' + ' '.join(extra))
    # Variants share source checkouts. Lock before fetch/configure can change HEAD.
    if args.command in ('setup', 'fetch', 'configure', 'build'):
        if os.geteuid() == 0:
            fail('Run the build as a regular user.')
        WORK.mkdir(parents=True, exist_ok=True)
        workspace_lock = (WORK / '.c930-build.lock').open('a')
        try:
            fcntl.flock(workspace_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fail('Another command is using the C930 sources in ' + str(WORK))
    if args.command == 'setup':
        if args.base_tools: run(['bash', ROOT / 'scripts/install-host-base.sh'])
        doctor()
        run([sys.executable, ROOT / 'scripts/host-runtime.py', 'fetch'])
        run([sys.executable, ROOT / 'scripts/host-runtime.py', 'build', 'all'])
        if args.activate: run(['bash', ROOT / 'scripts/activate-host-runtime.sh'])
        fetch('main', True)
    elif args.command == 'host': run([sys.executable, ROOT / 'scripts/host-runtime.py', args.action, args.component])
    elif args.command == 'doctor': doctor()
    elif args.command == 'fetch': fetch(args.variant, args.all)
    elif args.command == 'configure': configure(args.variant)
    elif args.command == 'build': build(args.variant, args.target, args.module)

if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode)
