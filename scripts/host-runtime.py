#!/usr/bin/env python3
"""Build Docker, its runtime, zsh and Oh My Zsh from local pinned sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
WORK = Path(os.environ.get('C930_HOST_WORK', str(ROOT / 'work/host-runtime'))).expanduser().resolve()
PREFIX = WORK / 'install'

def run(args, cwd=None, env=None):
    print('+', ' '.join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), cwd=cwd, env=env, check=True)

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def unpack(path, destination):
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path) as archive:
        for member in archive.getmembers():
            target = (destination / member.name).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise SystemExit('Archive path escapes destination: ' + member.name)
            if member.isdev() or member.isfifo():
                raise SystemExit('Unexpected source archive member: ' + member.name)
            if member.issym() or member.islnk():
                link = (target.parent / member.linkname).resolve() if member.issym() else (destination / member.linkname).resolve()
                if not link.is_relative_to(destination.resolve()):
                    raise SystemExit('Archive link escapes destination: ' + member.name)
        archive.extractall(destination)

def acquire():
    lock = json.loads((ROOT / 'host-runtime.lock.json').read_text())
    sources = WORK / 'sources'
    sources.mkdir(parents=True, exist_ok=True)
    for entry in lock['go']:
        target = sources / entry['file']
        if not target.exists():
            partial = target.with_suffix(target.suffix + '.part')
            urllib.request.urlretrieve(entry['url'], partial)
            if digest(partial) != entry['sha256']:
                raise SystemExit('Source archive hash mismatch: ' + entry['file'])
            partial.replace(target)
        if digest(target) != entry['sha256']:
            raise SystemExit('Source archive hash mismatch: ' + entry['file'])
    for name, entry in lock['repositories'].items():
        repo = sources / name
        if not repo.exists():
            run(['git', 'init', '--quiet', repo])
        if subprocess.check_output(['git', '-C', str(repo), 'status', '--porcelain'], text=True).strip():
            raise SystemExit('Modified source tree: ' + str(repo))
        if subprocess.run(['git', '-C', repo, 'cat-file', '-e', entry['commit'] + '^{commit}'], stderr=subprocess.DEVNULL).returncode:
            run(['git', '-C', repo, 'fetch', '--depth', '1', entry['url'], entry['commit']])
        run(['git', '-C', repo, 'checkout', '--quiet', '--detach', entry['commit']])
    print('HOST_RUNTIME_SOURCE_CACHE_READY')

def environment():
    env = os.environ.copy()
    env.update({'PATH': str(PREFIX / 'go/bin') + ':' + str(PREFIX / 'bin') + ':' + env['PATH'], 'GOTOOLCHAIN': 'local', 'GOPROXY': 'off', 'GOSUMDB': 'off', 'GONOSUMDB': '*', 'GOMODCACHE': str(WORK / 'gomodcache'), 'GOCACHE': str(WORK / 'gocache'), 'PKG_CONFIG_PATH': str(PREFIX / 'lib/pkgconfig'), 'CGO_CFLAGS': '-I' + str(PREFIX / 'include'), 'CGO_LDFLAGS': '-L' + str(PREFIX / 'lib') + ' -Wl,-rpath,' + str(PREFIX / 'lib'), 'GOMAXPROCS': os.environ.get('JOBS', '4')})
    return env

def build(component):
    lock = json.loads((ROOT / 'host-runtime.lock.json').read_text())
    sources = WORK / 'sources'
    PREFIX.mkdir(parents=True, exist_ok=True)
    (PREFIX / 'bin').mkdir(exist_ok=True)
    env = environment()
    jobs = os.environ.get('JOBS', '4')
    components = ('go', 'libseccomp', 'docker', 'zsh') if component == 'all' else (component,)
    needs = {'go': (), 'libseccomp': ('libseccomp',), 'zsh': ('zsh', 'ohmyzsh'),
             'docker': ('moby', 'docker-cli', 'containerd', 'runc', 'tini')}
    for name in sorted({n for part in components for n in needs[part]}):
        repo = sources / name
        if not (repo / '.git').is_dir():
            raise SystemExit('Missing local source: ' + name + '. Run ./c930 host fetch')
        head = subprocess.check_output(['git', '-C', repo, 'rev-parse', 'HEAD'], text=True).strip()
        if head != lock['repositories'][name]['commit'] or subprocess.check_output(['git', '-C', repo, 'status', '--porcelain']):
            raise SystemExit('Host source differs from lock: ' + name)
    if 'go' in components:
        previous = None
        for entry in lock['go']:
            path = sources / entry['file']
            if not path.is_file() or digest(path) != entry['sha256']:
                raise SystemExit('Missing verified source: run host-runtime.py fetch')
            builddir = WORK / 'build' / entry['version']
            src = builddir / 'go'
            if not (src / 'src/make.bash').exists():
                unpack(path, builddir)
            goenv = env.copy()
            goenv.update({'CGO_ENABLED': '0', 'GOROOT': str(src), 'GOMAXPROCS': jobs})
            if previous:
                goenv['GOROOT_BOOTSTRAP'] = str(previous)
            else:
                goenv.pop('GOROOT_BOOTSTRAP', None)
            stamp = src / '.c930-built'
            if stamp.exists() and stamp.read_text().strip() != entry['sha256']:
                raise SystemExit('Unexpected Go build stamp: ' + str(stamp))
            if not stamp.exists() or not (src / 'bin/go').is_file():
                run(['bash', './make.bash'], cwd=src / 'src', env=goenv)
                (src / '.c930-built').write_text(entry['sha256'] + '\n')
            previous = src
        go_link = PREFIX / 'go'
        if go_link.is_symlink(): go_link.unlink()
        if go_link.exists(): raise SystemExit('Refusing existing non-symlink Go prefix')
        go_link.symlink_to(previous, target_is_directory=True)
    if 'libseccomp' in components:
        src = sources / 'libseccomp'
        builddir = WORK / 'build/libseccomp'
        if not (builddir / 'configure').is_file():
            shutil.copytree(src, builddir, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git'))
            run(['bash', './autogen.sh'], cwd=builddir, env=env)
        run(['bash', './configure', '--prefix=' + str(PREFIX), '--disable-shared', '--enable-static'], cwd=builddir, env=env)
        run(['make', '-j' + jobs], cwd=builddir, env=env)
        run(['make', 'install'], cwd=builddir, env=env)
    if 'docker' in components:
        if not (PREFIX / 'go/bin/go').exists() or not (PREFIX / 'lib/libseccomp.a').is_file():
            raise SystemExit('Build the source Go bootstrap chain and libseccomp first')
        env['CGO_ENABLED'] = '1'
        commands = (
            ('runc', [], '.', 'runc'),
            ('containerd', ['no_btrfs'], './cmd/containerd', 'containerd'),
            ('containerd', ['no_btrfs'], './cmd/containerd-shim-runc-v2', 'containerd-shim-runc-v2'),
            ('containerd', ['no_btrfs'], './cmd/ctr', 'ctr'),
            ('moby', ['exclude_graphdriver_btrfs'], './cmd/dockerd', 'dockerd'),
            ('moby', ['exclude_graphdriver_btrfs'], './cmd/docker-proxy', 'docker-proxy'),
            ('docker-cli', [], './cmd/docker', 'docker'),
        )
        for name, tags, package, executable in commands:
            if name == 'runc': tags = ['seccomp']
            buildenv = env.copy()
            flags = ['-mod=vendor']
            ldflags = []
            if name in ('moby', 'docker-cli'):
                # Docker 28 explicitly requires GOPATH mode; vendor.mod is metadata only.
                import_path = 'github.com/docker/' + ('docker' if name == 'moby' else 'cli')
                gopath = WORK / 'gopath'
                link = gopath / 'src' / import_path
                link.parent.mkdir(parents=True, exist_ok=True)
                if not link.exists(): link.symlink_to(sources / name, target_is_directory=True)
                buildenv.update({'GO111MODULE': 'off', 'GOPATH': str(gopath)})
                flags = []
                package = import_path + package[1:]
                version_package = 'github.com/docker/docker/dockerversion' if name == 'moby' else 'github.com/docker/cli/cli/version'
                ldflags = ['-ldflags=-X ' + version_package + '.Version=28.5.2 -X ' + version_package + '.GitCommit=' + lock['repositories'][name]['commit'][:12]]
            run(['go', 'build', *flags, *ldflags, '-trimpath', '-tags=' + ','.join(tags), '-o', PREFIX / 'bin' / executable, package], cwd=sources / name, env=buildenv)
        tini = WORK / 'build/tini'
        run(['cmake', '-S', sources / 'tini', '-B', tini, '-DCMAKE_BUILD_TYPE=Release', '-DBUILD_TESTING=OFF'], env=env)
        run(['cmake', '--build', tini, '-j' + jobs], env=env)
        shutil.copy2(tini / 'tini', PREFIX / 'bin/docker-init')
        for executable in ('docker', 'dockerd', 'containerd', 'runc'):
            run([PREFIX / 'bin' / executable, '--version'], env=env)
    if 'zsh' in components:
        builddir = WORK / 'build/zsh'
        if not (builddir / 'configure').is_file():
            shutil.copytree(sources / 'zsh', builddir, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git'))
            run(['bash', './Util/preconfig'], cwd=builddir, env=env)
        run(['bash', './configure', '--prefix=' + str(PREFIX), '--enable-multibyte', '--with-tcsetpgrp'], cwd=builddir, env=env)
        run(['make', '-j' + jobs], cwd=builddir, env=env)
        run(['make', 'install.bin', 'install.modules', 'install.fns'], cwd=builddir, env=env)
        omz = PREFIX / 'share/oh-my-zsh'
        shutil.copytree(sources / 'ohmyzsh', omz, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git'))
        startup = PREFIX / 'c930.zshrc'
        startup.write_text('export ZSH=' + str(omz) + '\nZSH_THEME="robbyrussell"\nplugins=(git)\nzstyle ":omz:update" mode disabled\nsource "$ZSH/oh-my-zsh.sh"\n')
        run([PREFIX / 'bin/zsh', '-f', '-c', 'source "$1"; print C930_ZSH_SOURCE_PASS', 'c930', startup], env=env)
    print('HOST_RUNTIME_SOURCE_BUILD_PASS', component, PREFIX)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('fetch', 'build'))
    parser.add_argument('component', nargs='?', choices=('all', 'go', 'libseccomp', 'docker', 'zsh'), default='all')
    args = parser.parse_args()
    if os.geteuid() == 0: raise SystemExit('Build host tools as a regular user')
    if str(WORK).startswith('/mnt/'): raise SystemExit('Use a Linux filesystem for host source builds')
    if args.action == 'fetch': acquire()
    else: build(args.component)

if __name__ == '__main__':
    try: main()
    except subprocess.CalledProcessError as error: raise SystemExit(error.returncode)
