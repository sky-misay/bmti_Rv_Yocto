#!/usr/bin/env python3
"""Synchronize explicit branches and tags through Git; refuse divergent history."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from urllib.parse import urlsplit

class Conflict(RuntimeError):
    pass

def git(repo, *args, check=True):
    process = subprocess.run(['git', '-C', str(repo), *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and process.returncode:
        raise Conflict(process.stderr.strip() or 'Git command failed')
    return process

def safe_url(value):
    if not value or value.startswith('-') or '\n' in value or '\r' in value or re.match(r'^[\w+-]+::', value):
        raise Conflict('Invalid endpoint')
    parsed = urlsplit(value)
    if parsed.scheme in ('http', 'https') and (parsed.username or parsed.password):
        raise Conflict('Keep credentials in SSH or the Git credential helper, outside URLs/configs')
    return value

def ancestor(repo, old, new):
    return git(repo, 'merge-base', '--is-ancestor', old, new, check=False).returncode == 0

def choose_head(repo, values, preferred=None):
    """A selected source cannot overwrite work present on any other endpoint."""
    unique = list(dict.fromkeys(values.values()))
    if not unique:
        return None
    candidates = [oid for oid in unique if all(ancestor(repo, old, oid) for old in unique)]
    if not candidates:
        raise Conflict('Divergent branch histories: ' + json.dumps(values, sort_keys=True))
    candidate = candidates[0]
    if preferred in values and values[preferred] != candidate:
        raise Conflict('Selected source is behind another endpoint; merge/push it first')
    return candidate

def read_refs(repo, prefix):
    text = git(repo, 'for-each-ref', '--format=%(refname) %(objectname)', prefix).stdout
    return dict(line.split(' ', 1) for line in text.splitlines())

def endpoint_refs(repo, name, url, branches, tags):
    endpoint = url if isinstance(url, dict) else {'url': url}
    url = safe_url(endpoint['url'])
    namespace = 'refs/c930-sync/' + hashlib.sha256((name + url).encode()).hexdigest()[:16]
    # '+' only refreshes our private observation namespace. User branches are never forced.
    specs = ['+refs/heads/*:' + namespace + '/heads/*']
    if tags:
        specs.append('+refs/tags/*:' + namespace + '/tags/*')
    flags = transport_flags(endpoint, 'upload-pack')
    git(repo, 'fetch', '--no-tags', '--prune', *flags, url, *specs)
    observed = read_refs(repo, namespace)
    result = {}
    for ref, oid in observed.items():
        suffix = ref[len(namespace) + 1:]
        if suffix.startswith('heads/') and suffix[6:] in branches:
            result['refs/' + suffix] = oid
        elif tags and suffix.startswith('tags/'):
            result['refs/' + suffix] = oid
    return result

def transport_flags(endpoint, operation):
    if endpoint.get('transport') != 'windows-smb':
        return []
    helper = Path(__file__).with_name('windows_git_transport.py')
    command = shlex.join([sys.executable, str(helper), operation])
    return [('--upload-pack=' if operation == 'upload-pack' else '--receive-pack=') + command]

@contextlib.contextmanager
def repository_lock(repo):
    path = Path(git(repo, 'rev-parse', '--absolute-git-dir').stdout.strip()) / 'c930-sync.lock'
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise Conflict('Another synchronization is active (or a stale lock needs review): ' + str(path))
    try:
        os.write(descriptor, str(os.getpid()).encode())
        os.close(descriptor)
        yield
    finally:
        path.unlink(missing_ok=True)

def plan_repository(repo, endpoints, branches, tags, preferred):
    if git(repo, 'status', '--porcelain').stdout.strip():
        raise Conflict('Uncommitted or untracked work in ' + str(repo))
    all_refs = {'local': {k: v for k, v in read_refs(repo, 'refs/heads').items() if k[11:] in branches}}
    if tags:
        all_refs['local'].update(read_refs(repo, 'refs/tags'))
    for name, url in endpoints.items():
        all_refs[name] = endpoint_refs(repo, name, url, branches, tags)
    desired = {}
    for ref in sorted(set().union(*(refs.keys() for refs in all_refs.values()))):
        values = {name: refs[ref] for name, refs in all_refs.items() if ref in refs}
        if ref.startswith('refs/tags/'):
            if len(set(values.values())) != 1:
                raise Conflict('Tag differs between endpoints: ' + ref)
            desired[ref] = next(iter(values.values()))
        else:
            desired[ref] = choose_head(repo, values, preferred)
    current = git(repo, 'symbolic-ref', '-q', 'HEAD', check=False).stdout.strip()
    linked = git(repo, 'worktree', 'list', '--porcelain').stdout
    for ref, oid in desired.items():
        old = all_refs['local'].get(ref)
        if old != oid and ref != current and ('branch ' + ref + '\n') in linked:
            raise Conflict('Branch is checked out in another worktree: ' + ref)
    return {'repo': str(repo), 'endpoints': endpoints, 'observed': all_refs, 'desired': desired, 'current': current}

def apply_plan(plan):
    repo = Path(plan['repo'])
    # Push only fast-forward updates. Git rechecks remote races, including an atomic per-endpoint update.
    for name, url in plan['endpoints'].items():
        endpoint = url if isinstance(url, dict) else {'url': url}
        if endpoint.get('read_only'):
            print('SYNC_SOURCE_READ_ONLY', repo.name, name, flush=True)
            continue
        flags = transport_flags(endpoint, 'receive-pack')
        refspecs = [oid + ':' + ref for ref, oid in plan['desired'].items() if plan['observed'][name].get(ref) != oid]
        if refspecs:
            git(repo, 'push', '--atomic', *flags, safe_url(endpoint['url']), *refspecs)
        print('SYNC_ENDPOINT_OK', repo.name, name, flush=True)
    for ref, oid in plan['desired'].items():
        old = plan['observed']['local'].get(ref)
        if old == oid:
            continue
        if ref == plan['current']:
            git(repo, 'merge', '--ff-only', oid)
        else:
            git(repo, 'update-ref', ref, oid, old or '0' * 40)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path(__file__).resolve().parents[1] / 'sync.local.json')
    parser.add_argument('--repo', help='limit to kernel, uboot, llvm or yocto')
    parser.add_argument('--source', help='preferred source endpoint name; still refuses to overwrite newer work')
    parser.add_argument('--source-url', help='one temporary upstream URL; requires --repo')
    parser.add_argument('--apply', action='store_true', help='default is a read-only plan')
    parser.add_argument('--init', action='store_true', help='with --apply, initialize missing local checkouts on a new computer')
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    entries = config['repositories']
    if args.source_url and not args.repo:
        parser.error('--source-url requires --repo')
    if args.init and not args.apply:
        parser.error('--init creates working directories and requires --apply')
    if args.repo:
        if args.repo not in entries:
            parser.error('unknown repository')
        entries = {args.repo: entries[args.repo]}
    plans = []
    with contextlib.ExitStack() as locks:
        for name, entry in entries.items():
            repo = Path(os.path.expandvars(entry['path'])).expanduser().resolve()
            if not (repo / '.git').exists():
                if not args.init:
                    raise Conflict('Expected a Git checkout at ' + str(repo) + '. For a new PC use --init --apply.')
                repo.mkdir(parents=True, exist_ok=True)
                if any(repo.iterdir()):
                    raise Conflict('Cannot initialize a nonempty directory: ' + str(repo))
                git(repo, 'init', '--quiet', '-b', 'main')
            if Path(git(repo, 'rev-parse', '--show-toplevel').stdout.strip()).resolve() != repo:
                raise Conflict('Not the root of a working tree: ' + str(repo))
            endpoints = dict(entry['endpoints'])
            if args.source_url:
                endpoints['upstream'] = {'url': safe_url(args.source_url), 'read_only': True}
            preferred = 'upstream' if args.source_url else args.source
            if preferred and preferred not in endpoints and preferred != 'local':
                parser.error('preferred source is not configured: ' + preferred)
            locks.enter_context(repository_lock(repo))
            plan = plan_repository(repo, endpoints, config.get('branches', ['main', 'c930-single-core', 'c930-paladin-fastboot']), config.get('tags', True), preferred)
            plans.append(plan)
            print('SYNC_PLAN', name, json.dumps(plan['desired'], sort_keys=True))
        # All repositories are checked before the first remote is updated.
        if args.apply:
            for plan in plans:
                apply_plan(plan)
    report = {'applied': args.apply, 'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'repositories': plans}
    destination = args.config.parent / 'sync-report.json'
    destination.write_text(json.dumps(report, indent=2) + '\n')
    print('SYNC_COMPLETE' if args.apply else 'SYNC_PLAN_READY', destination)

if __name__ == '__main__':
    try:
        main()
    except (Conflict, OSError, ValueError) as error:
        print('SYNC_STOPPED:', error, file=sys.stderr)
        raise SystemExit(1)
