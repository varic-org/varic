"""A repo whose hooks run `pre-commit` gets it installed, the way a developer installs it once.

Seen in prod (S10-001): a husky pre-commit hook ran lint-staged, then `pre-commit`; the worker
box had none, so the guard's re-check failed with 127 and the ticket was blocked.

Run: cd services && python3 -m unittest runner.tests.test_hook_tools
"""

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main

ht = main._hook_tools
FAKE = b'import sys\nprint("fake pre-commit", *sys.argv[1:])\n'


def git(cwd, *args):
    return subprocess.run(['git', '-C', cwd, '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
                          capture_output=True, text=True, check=True)  # fmt: skip


def repo(config=''):
    d = os.path.realpath(tempfile.mkdtemp(prefix='hooktools-'))
    git(d, 'init', '-q', '-b', 'main')
    if config:
        os.makedirs(os.path.dirname(os.path.join(d, config)) or d, exist_ok=True)
        with open(os.path.join(d, config), 'w') as f:
            f.write('repos: []\n')
        git(d, 'add', '-A')
    git(d, 'commit', '-q', '--allow-empty', '-m', 'init')
    return d


class HookToolsTest(unittest.TestCase):
    def setUp(self):
        self.store = tempfile.mkdtemp(prefix='hooktools-store-')
        self.addCleanup(shutil.rmtree, self.store, True)
        patches = [
            mock.patch.object(main, 'REPOS_DIR', self.store),
            mock.patch.object(ht, 'PRE_COMMIT_SHA256', hashlib.sha256(FAKE).hexdigest()),
            # the runner's own PATH: system tools only, no pre-commit of its own
            mock.patch.object(
                main._commit_guard,
                'STARTUP_PATH',
                os.path.dirname(shutil.which('python3')) + ':/usr/bin:/bin',
            ),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        if shutil.which('pre-commit', path=main._commit_guard.STARTUP_PATH):
            self.skipTest('this machine has pre-commit beside python3')

    def _repo(self, config=''):
        d = repo(config)
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def _urlopen(self, body=FAKE):
        return mock.patch.object(ht.urllib.request, 'urlopen',
                                 side_effect=lambda *a, **k: io.BytesIO(body))  # fmt: skip

    def test_a_repo_with_a_config_anywhere_needs_it(self):
        self.assertTrue(ht.needs(self._repo('.pre-commit-config.yaml')))
        self.assertTrue(ht.needs(self._repo('backend/.pre-commit-config.yaml')))
        self.assertFalse(ht.needs(self._repo()))

    def test_installs_the_pinned_zipapp_and_it_runs(self):
        with self._urlopen() as op:
            d = ht.ensure(self._repo('.pre-commit-config.yaml'))
        self.assertEqual(op.call_args.args[0], ht.URL)
        out = subprocess.run([os.path.join(d, 'pre-commit'), '--version'],
                             capture_output=True, text=True, check=True)  # fmt: skip
        self.assertEqual(out.stdout.strip(), 'fake pre-commit --version')
        with self._urlopen() as op:  # installed once
            self.assertEqual(ht.ensure(self._repo('.pre-commit-config.yaml')), d)
        op.assert_not_called()

    def test_a_download_that_does_not_match_its_sha256_is_not_kept(self):
        with self._urlopen(b'tampered'):
            self.assertEqual(ht.ensure(self._repo('.pre-commit-config.yaml')), '')
        self.assertEqual(ht.bin_dir(), '')

    def test_no_config_or_a_network_failure_installs_nothing(self):
        with self._urlopen() as op:
            self.assertEqual(ht.ensure(self._repo()), '')
        op.assert_not_called()
        with mock.patch.object(ht.urllib.request, 'urlopen', side_effect=OSError('offline')):
            self.assertEqual(ht.ensure(self._repo('.pre-commit-config.yaml')), '')

    def test_one_already_on_the_runners_path_is_used_as_it_is(self):
        own = tempfile.mkdtemp(prefix='hooktools-own-')
        self.addCleanup(shutil.rmtree, own, True)
        with open(os.path.join(own, 'pre-commit'), 'w') as f:
            f.write('#!/bin/sh\n')
        os.chmod(os.path.join(own, 'pre-commit'), 0o755)
        startup = f'{own}:{main._commit_guard.STARTUP_PATH}'
        with mock.patch.object(main._commit_guard, 'STARTUP_PATH', startup), self._urlopen() as op:
            self.assertEqual(ht.ensure(self._repo('.pre-commit-config.yaml')), '')
        op.assert_not_called()

    def test_the_ais_commit_and_the_guards_recheck_both_find_it(self):
        d = self._repo('.pre-commit-config.yaml')
        with self._urlopen():
            tools = ht.ensure(d)
        self.assertIn(tools, main._worktree_home.env({'PATH': '/bin'}, d)['PATH'].split(':'))
        self.assertIn(tools, main._commit_guard.clean_env(d)['PATH'].split(':'))
        # a hook that runs `pre-commit`, as heymarvin's husky hook does, now passes
        hook = os.path.join(d, '.git', 'hooks', 'pre-commit')
        with open(hook, 'w') as f:
            f.write('#!/bin/sh\npre-commit run || exit 1\n')
        os.chmod(hook, 0o755)
        with open(os.path.join(d, 'a.txt'), 'w') as f:
            f.write('a\n')
        git(d, 'add', 'a.txt')
        run = subprocess.run(['git', '-C', d, '-c', 'user.email=t@t', '-c', 'user.name=t',
                              'commit', '-q', '-m', 'x'], capture_output=True, text=True,
                             env=main._commit_guard.clean_env(d))  # fmt: skip
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
