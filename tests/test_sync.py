import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/sync.py'

def run(*args, cwd=None, check=True):
    return subprocess.run(list(map(str, args)), cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check)

class SynchronizationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pc1 = self.root / 'pc1'
        self.pc2 = self.root / 'pc2'
        self.nas = self.root / 'nas.git'
        self.forgejo = self.root / 'forgejo.git'
        run('git', 'init', '-q', '-b', 'main', self.pc1)
        for key, value in (('user.name', 'test'), ('user.email', 'test@example.invalid')):
            run('git', 'config', key, value, cwd=self.pc1)
        self.commit(self.pc1, 'initial')
        run('git', 'tag', 'v1', cwd=self.pc1)
        for path in (self.nas, self.forgejo): run('git', 'init', '-q', '--bare', path)
        self.config = self.root / 'sync.json'
        self.config.write_text(json.dumps({'branches': ['main'], 'tags': True, 'repositories': {'kernel': {'path': str(self.pc1), 'endpoints': {'nas': str(self.nas), 'forgejo': str(self.forgejo)}}}}))

    def commit(self, repo, text):
        (repo / 'content').write_text(text)
        run('git', 'add', 'content', cwd=repo)
        run('git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', text, cwd=repo)
        return run('git', 'rev-parse', 'HEAD', cwd=repo).stdout.strip()

    def sync(self, *args, check=True):
        return run('python3', SCRIPT, '--config', self.config, *args, check=check)

    def oid(self, repo, ref='main'):
        return run('git', '--git-dir=' + str(repo), 'rev-parse', ref).stdout.strip()

    def test_plan_does_not_publish(self):
        self.sync()
        self.assertNotEqual(run('git', '--git-dir=' + str(self.nas), 'show-ref', check=False).returncode, 0)

    def test_round_trip_two_computers_and_tags(self):
        self.sync('--apply')
        run('git', 'clone', '-q', '-b', 'main', self.nas, self.pc2)
        new = self.commit(self.pc2, 'second computer')
        run('git', 'push', '-q', str(self.nas), 'main', cwd=self.pc2)
        self.sync('--source', 'nas', '--apply')
        self.assertEqual(self.oid(self.forgejo), new)
        self.assertEqual(run('git', 'rev-parse', 'HEAD', cwd=self.pc1).stdout.strip(), new)
        self.assertEqual(self.oid(self.forgejo, 'v1'), self.oid(self.nas, 'v1'))

    def test_divergence_keeps_both_remote_histories(self):
        self.sync('--apply')
        run('git', 'clone', '-q', '-b', 'main', self.nas, self.pc2)
        left = self.commit(self.pc1, 'pc1 change')
        right = self.commit(self.pc2, 'pc2 change')
        run('git', 'push', '-q', str(self.nas), 'main', cwd=self.pc2)
        before = self.oid(self.forgejo)
        result = self.sync('--apply', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Divergent branch histories', result.stderr)
        self.assertEqual(self.oid(self.nas), right)
        self.assertEqual(self.oid(self.forgejo), before)
        self.assertEqual(run('git', 'rev-parse', 'HEAD', cwd=self.pc1).stdout.strip(), left)

    def test_dirty_tree_is_preserved(self):
        (self.pc1 / 'content').write_text('uncommitted')
        result = self.sync('--apply', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.pc1 / 'content').read_text(), 'uncommitted')

    def test_temporary_source_is_not_a_push_destination(self):
        self.sync('--apply')
        run('git', 'clone', '-q', '-b', 'main', self.nas, self.pc2)
        new = self.commit(self.pc2, 'upstream change')
        # A normal remote would also receive the new local-only tag.
        run('git', 'tag', 'local-only', cwd=self.pc1)
        self.sync('--repo', 'kernel', '--source-url', self.pc2, '--apply')
        self.assertEqual(self.oid(self.nas), new)
        self.assertEqual(self.oid(self.forgejo), new)
        self.assertEqual(run('git', 'tag', '-l', 'local-only', cwd=self.pc2).stdout, '')
        self.assertEqual(self.oid(self.nas, 'local-only'), self.oid(self.forgejo, 'local-only'))

    def test_new_pc_can_initialize_from_shared_endpoints(self):
        self.sync('--apply')
        config = json.loads(self.config.read_text())
        config['repositories']['kernel']['path'] = str(self.pc2)
        self.config.write_text(json.dumps(config))
        self.sync('--init', '--apply')
        self.assertEqual((self.pc2 / 'content').read_text(), 'initial')
        self.assertEqual(run('git', 'rev-parse', 'HEAD', cwd=self.pc2).stdout.strip(), self.oid(self.nas))
        self.assertEqual(run('git', 'status', '--porcelain', cwd=self.pc2).stdout, '')

    def test_conflicting_tag_stops_before_any_publication(self):
        self.sync('--apply')
        run('git', 'clone', '-q', '-b', 'main', self.nas, self.pc2)
        changed = self.commit(self.pc2, 'tag change')
        run('git', 'tag', '-f', 'v1', changed, cwd=self.pc2)
        run('git', 'push', '-q', '--force', str(self.nas), 'refs/tags/v1', cwd=self.pc2)
        before = self.oid(self.forgejo, 'v1')
        result = self.sync('--apply', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.oid(self.forgejo, 'v1'), before)

if __name__ == '__main__': unittest.main()
