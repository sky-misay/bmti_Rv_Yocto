# No prebuilt SDK, libc, compiler, binary Go bootstrap or remote sstate.
python () {
    import re
    pn = d.getVar('PN') or ''
    if '-external' in pn or pn.startswith('go-binary'):
        raise bb.parse.SkipRecipe('C930 requires this component to be built from source')
    if d.getVar('OPENEULER_PREBUILT_TOOLS_ENABLE') == 'yes':
        bb.fatal('Prebuilt openEuler host tools are disabled for C930')
    if (d.getVar('TCMODE') or '').startswith('external'):
        bb.fatal('External binary toolchains are disabled for C930')
    for uri in (d.getVar('SRC_URI') or '').split():
        path = uri.split(';', 1)[0].lower()
        if path.endswith(('.deb', '.rpm', '.ipk', '.run')) and not path.endswith(('.src.rpm', '.nosrc.rpm')):
            raise bb.parse.SkipRecipe('Binary build input is forbidden: ' + uri)
    for task in ('do_configure', 'do_compile', 'do_install'):
        d.setVarFlag(task, 'network', '0')
}

# openEuler has its own Git fetcher. Enforce offline mode there as well.
def download_repo(d, repo_dir, repo_url, version=None):
    import os, subprocess
    if not version or len(version) != 40:
        bb.fatal('openEuler source must be pinned to a commit: ' + repo_url)
    offline = d.getVar('BB_NO_NETWORK') == '1'
    if not os.path.isdir(os.path.join(repo_dir, '.git')):
        if offline:
            bb.fatal('Missing local source cache: ' + repo_dir + '; run ./c930 fetch --all')
        os.makedirs(repo_dir, exist_ok=True)
        subprocess.run(['git', 'init', '--quiet', repo_dir], check=True)
    prefix = ['git', '-C', repo_dir]
    present = subprocess.run(prefix + ['cat-file', '-e', version + '^{commit}'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not present:
        if offline:
            bb.fatal('Source commit missing from local cache: ' + repo_url + ' ' + version)
        subprocess.run(prefix + ['fetch', '--depth', '1', repo_url, version], check=True)
    dirty = subprocess.check_output(prefix + ['status', '--porcelain', '--untracked-files=no'], text=True)
    if dirty:
        bb.fatal('Refusing to overwrite modified cached source: ' + repo_dir)
    env = os.environ.copy()
    env['GIT_LFS_SKIP_SMUDGE'] = '1'
    subprocess.run(prefix + ['checkout', '--quiet', '--detach', version], check=True, env=env)
    # LFS fetch is only allowed in the explicit acquisition phase.
    if os.path.isfile(os.path.join(repo_dir, '.gitattributes')):
        pointers = subprocess.run(prefix + ['lfs', 'ls-files'], text=True, stdout=subprocess.PIPE, check=True).stdout
        if any(' - ' in line for line in pointers.splitlines()):
            if offline:
                bb.fatal('Unmaterialized source LFS objects: ' + repo_dir)
            subprocess.run(prefix + ['lfs', 'fetch', repo_url, version], check=True)
            subprocess.run(prefix + ['lfs', 'checkout'], check=True)
