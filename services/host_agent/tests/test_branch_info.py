"""The branch a setup checks out, never a guessed `main` (R744).

Run: PYTHONPATH=services python -m unittest host_agent.tests.test_branch_info -v
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import branch_info, config, executor_git, ref_clone, work
from host_agent.tests.test_agent import FakeClient
from host_agent.tests.test_ref_clone import _git
from setup_core import branch_facts

OLD = '2025-01-27T09:00:00+00:00'


def commit(cwd, msg, when=''):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}
    if when:
        env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q',
                    '--allow-empty', '-m', msg], cwd=cwd, env=env, check=True)  # fmt: skip


class BranchInfoTest(unittest.TestCase):
    """An origin whose default is `trunk` -- neither main nor master -- and a stale `main`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = self.tmp / 'origin'
        self.origin.mkdir()
        _git(self.origin, 'init', '-q', '-b', 'main')
        (self.origin / 'runtime.txt').write_text('python-3.9.5\n')
        _git(self.origin, 'add', '-A')
        commit(self.origin, 'old main', OLD)
        _git(self.origin, 'checkout', '-q', '-b', 'trunk')
        (self.origin / 'runtime.txt').write_text('python-3.11.9\n')
        _git(self.origin, 'add', '-A')
        commit(self.origin, 'trunk today')
        self.cfg = config.Config(url='https://uat.varic.ai', token='t' * 8, name='b',
                                 workspace_root=str(self.tmp / 'ws'))  # fmt: skip
        for patcher in (
            mock.patch.object(executor_git, 'SYNC_PROTOCOLS', ('file',)),
            mock.patch.object(work, '_remote', lambda repo: str(self.origin)),
            mock.patch.object(ref_clone, '_remote', lambda repo: str(self.origin)),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def unit(self, **kw):
        self.n = getattr(self, 'n', 0) + 1
        return {'work_id': self.n, 'kind': 'setup', 'project_id': 7, 'github_repo': 'o/acme', **kw}

    def test_no_branch_named_checks_out_the_remotes_default(self):
        facts: dict = {}
        ws, head = work.checkout(self.cfg, work=self.unit(default_branch=''), token='', facts=facts)
        self.assertEqual(head, _git(self.origin, 'rev-parse', 'trunk'))
        self.assertIn('3.11.9', (Path(ws) / 'runtime.txt').read_text())
        self.assertEqual((facts['name'], facts['default']), ('trunk', 'trunk'))
        self.assertFalse(branch_facts.stale(facts))

    def test_a_stale_branch_is_recorded_with_its_date_and_the_default_head(self):
        facts: dict = {}
        work.checkout(self.cfg, work=self.unit(default_branch='main'), token='', facts=facts)
        self.assertEqual((facts['name'], facts['default']), ('main', 'trunk'))
        self.assertEqual(facts['commit'], _git(self.origin, 'rev-parse', 'main'))
        self.assertEqual(time.strftime('%Y-%m-%d', time.gmtime(facts['date'])), '2025-01-27')
        self.assertEqual(facts['default_commit'], _git(self.origin, 'rev-parse', 'trunk'))
        self.assertTrue(branch_facts.stale(facts))
        self.assertIn('default branch is `trunk` (changed today)', branch_facts.line(facts))

    def test_the_default_moving_later_is_seen(self):
        work.checkout(self.cfg, work=self.unit(default_branch='main'), token='')
        _git(self.origin, 'checkout', '-q', '-b', 'develop')
        _git(self.origin, 'symbolic-ref', 'HEAD', 'refs/heads/develop')
        facts: dict = {}
        work.checkout(self.cfg, work=self.unit(default_branch='main'), token='', facts=facts)
        self.assertEqual(facts['default'], 'develop')

    def test_a_reference_clone_with_no_branch_takes_the_remotes_default(self):
        payload = ref_clone.run(self.cfg, FakeClient(), self.unit(kind='clone'), None)
        self.assertTrue(payload['ok'], payload)
        self.assertEqual(payload['detail']['head'], _git(self.origin, 'rev-parse', 'trunk'))

    def test_a_folder_reports_its_checked_out_branch_and_origin_head(self):
        clone = self.tmp / 'clone'
        _git(self.tmp, 'clone', '-q', str(self.origin), str(clone))
        _git(clone, 'checkout', '-q', 'main')
        got = branch_info.local(str(clone))
        self.assertEqual((got['name'], got['default']), ('main', 'trunk'))
        self.assertTrue(branch_facts.stale(got))
        said = executor_git.default_branch(str(clone), 30)
        self.assertEqual((said['origin'], said['checked_out']), ('trunk', 'main'))

    def test_a_folders_default_is_never_a_guessed_master(self):
        repo = self.tmp / 'solo'
        repo.mkdir()
        _git(repo, 'init', '-q', '-b', 'master')
        commit(repo, 'one')
        _git(repo, 'checkout', '-q', '-b', 'feature')
        self.assertEqual(
            executor_git.default_branch(str(repo), 30),
            {'branch': 'feature', 'origin': '', 'checked_out': 'feature'},
        )
        got = branch_info.local(str(repo))
        self.assertEqual(got['name'], 'feature')
        self.assertNotIn('default', got)

    def test_a_folder_that_is_not_a_repository_is_not_a_detached_head(self):
        plain = self.tmp / 'plain'
        plain.mkdir()
        with self.assertRaises(executor_git.GitError) as said:
            executor_git.default_branch(str(plain), 30)
        self.assertEqual(said.exception.code, 'notgit')


if __name__ == '__main__':
    unittest.main()
