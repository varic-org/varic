"""Two things a workstream's merge cell says and does that it did not before.

* `deliver`: the third merge-op. A run's push was refused; the person pressed "Retry
  delivery". The runner pushes the branch and opens the pull request -- the same
  `deliver_to_github` a finished run calls -- and no model runs.
* a ship that only moved a branch in the person's own folder SAYS so: how far their
  branch is now ahead of `origin`, which was not pushed.

  PYTHONPATH=services python -m unittest runner.tests.test_deliver_op -v
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main
from runner.main import _git_ship_branch

CREDS = {'github_token': 'tok', 'github_repo': 'o/r', 'default_branch': 'main'}
OP = {
    'op': 'deliver',
    'stream_id': 7,
    'base_branch': 'runner/feat/s7',
    'default_branch': 'main',
    'delivery_mode': 'pr',
    'ticket_ids': ['S7-001'],
    'ticket_titles': ['Add subtract'],
    'pr_title': '',
}


class DeliverOpTests(unittest.TestCase):
    def _run(self, delivered, creds=CREDS):
        posted, calls = [], []

        def deliver(**kwargs):
            calls.append(kwargs)
            return delivered

        with (
            mock.patch.object(main, '_fetch_credentials', return_value=creds),
            mock.patch.object(main, 'apply_claude_auth'),
            mock.patch.object(main._delivery_mod, 'deliver_to_github', deliver),
            mock.patch.object(
                main, '_post_merge_op_result', lambda b, h, sid, op, res: posted.append((op, res))
            ),
            mock.patch.object(main, 'LOCAL_REPO', '/tmp/the-folder'),
            mock.patch('subprocess.run') as git,
        ):
            main._run_merge_op_cell(dict(OP), 'rt', 'http://x', {})
        return posted, calls, git

    def test_it_pushes_the_branch_with_the_runs_own_delivery_and_reports_the_pr(self):
        posted, calls, _ = self._run(('done', [], None, 'https://github.com/o/r/pull/3'))
        (call,) = calls
        self.assertEqual(call['branch'], 'runner/feat/s7')
        self.assertEqual(call['pr_base'], 'main')
        self.assertEqual(call['delivery_mode'], 'pr')
        self.assertEqual(call['ticket_ids'], ['S7-001'])
        self.assertEqual(call['data']['ticket_titles'], ['Add subtract'])
        self.assertEqual(call['cwd'], '/tmp/the-folder')
        self.assertTrue(call['has_github_creds'])
        self.assertEqual(
            posted,
            [
                (
                    'deliver',
                    {
                        'outcome': 'delivered',
                        'pr_url': 'https://github.com/o/r/pull/3',
                        'deliver_as': '',
                    },
                )
            ],
        )

    def test_a_delivery_refused_again_reports_the_reason(self):
        why = ('delivery', 'git push of runner/feat/s7 failed: 403')
        posted, _, _ = self._run(('failed', [why[1]], why, ''))
        self.assertEqual(
            posted, [('deliver', {'outcome': 'failed', 'note': why[1], 'deliver_as': ''})]
        )

    def test_with_no_github_connected_it_says_so_and_pushes_nothing(self):
        posted, calls, _ = self._run(None, creds={})
        self.assertEqual(calls, [])
        self.assertEqual(posted[0][1]['outcome'], 'failed')
        self.assertIn('GitHub', posted[0][1]['note'])

    def test_it_checks_nothing_out(self):
        _, _, git = self._run(('done', [], None, ''))
        self.assertEqual([c for c in git.call_args_list if 'add' in c.args[0]], [])


def _git(d, *a):
    return subprocess.run(['git', '-C', d, *a], capture_output=True, text=True, check=True)


class LocalShipSaysWhereItStoppedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ship-note-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = os.path.join(self.tmp, 'origin.git')
        self.repo = os.path.join(self.tmp, 'repo')
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', self.origin], check=True)
        subprocess.run(['git', 'init', '-q', '-b', 'main', self.repo], check=True)
        _git(self.repo, 'config', 'user.email', 's@l')
        _git(self.repo, 'config', 'user.name', 's')
        self._commit('base')

    def _commit(self, name):
        with open(os.path.join(self.repo, name), 'w') as f:
            f.write(name)
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', name)

    def _ship(self):
        _git(self.repo, 'checkout', '-q', '-b', 'stream')
        self._commit('one')
        self._commit('two')
        _git(self.repo, 'checkout', '-q', 'main')
        with mock.patch('runner.main.LOCAL_REPO', self.repo):
            return _git_ship_branch(self.repo, 'stream', 'main')

    def test_a_ship_ahead_of_origin_says_by_how_much_and_that_it_was_not_pushed(self):
        _git(self.repo, 'remote', 'add', 'origin', self.origin)
        _git(self.repo, 'push', '-q', '-u', 'origin', 'main')
        res = self._ship()
        self.assertEqual(res['outcome'], 'shipped')
        self.assertEqual(
            res['note'],
            'Shipped on this computer only: main is 2 commits ahead of origin/main and was '
            'not pushed.',
        )
        self.assertEqual(
            _git(self.origin, 'rev-list', '--count', 'main').stdout.strip(), '1', 'it pushed'
        )

    def test_a_folder_with_no_origin_has_nothing_to_add(self):
        res = self._ship()
        self.assertEqual(res['outcome'], 'shipped')
        self.assertFalse(res.get('note'))


if __name__ == '__main__':
    unittest.main()
