"""Push under a different name: GitHub refused the workstream's branch NAME, so the same
commits go out under one the person chose, and the pull request opens from that name.

    PYTHONPATH=services python -m unittest runner.tests.test_deliver_as -v
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main, redeliver
from runner.delivery import deliver_to_github
from runner.tests.test_push_failure import HOOK

OLD = 'runner/feat/add-height-s5'
NEW = 'feat/UF-1234-add-height'
OP = {
    'op': 'deliver',
    'stream_id': 5,
    'base_branch': OLD,
    'default_branch': 'main',
    'delivery_mode': 'pr',
    'ticket_ids': ['S5-001'],
    'ticket_titles': ['Add height'],
    'pr_title': '',
}


def _done(stdout=''):
    return subprocess.CompletedProcess([], 0, stdout, '')


class PushUnderANewNameTests(unittest.TestCase):
    def _deliver(self, runs, **kw):
        calls = []

        def run(argv, **_):
            calls.append(argv)
            return runs(argv)

        with (
            mock.patch('subprocess.run', run),
            mock.patch('shutil.which', return_value='/usr/bin/gh'),
            mock.patch.object(main, '_write_askpass_script', return_value='/nonexistent'),
        ):
            out = deliver_to_github(
                status='done',
                branch=OLD,
                worktree_path='/tmp',
                data=dict(OP),
                ticket_ids=['S5-001'],
                delivery_mode='pr',
                is_local_delivery=False,
                pr_base='develop',
                has_github_creds=True,
                cred_github_token='tok',
                cred_github_repo='o/r',
                cred_default_branch='main',
                **kw,
            )
        return out, calls

    def test_the_local_branch_is_pushed_to_the_new_name_and_the_pr_opens_from_it(self):
        def runs(argv):
            if argv[:3] == ['gh', 'pr', 'view']:
                return subprocess.CompletedProcess(argv, 1, '', 'no pull requests found')
            return _done(
                'https://github.com/o/r/pull/9' if argv[:3] == ['gh', 'pr', 'create'] else ''
            )

        (status, _, error, pr_url), calls = self._deliver(runs, remote_branch=NEW)
        self.assertEqual((status, error, pr_url), ('done', None, 'https://github.com/o/r/pull/9'))
        push = next(c for c in calls if 'push' in c)
        self.assertEqual(push[-1], f'{OLD}:refs/heads/{NEW}')
        view = next(c for c in calls if c[:3] == ['gh', 'pr', 'view'])
        self.assertEqual(view[3], NEW)
        create = next(c for c in calls if c[:3] == ['gh', 'pr', 'create'])
        self.assertEqual(create[create.index('--head') + 1], NEW)

    def test_a_name_github_already_has_for_other_commits_is_never_pushed(self):
        def runs(argv):
            if 'ls-remote' in argv:
                return _done(f'aaaa\trefs/heads/{NEW}\n')
            if 'rev-parse' in argv:
                return _done('bbbb\n')
            return _done()

        (status, _, error, _), calls = self._deliver(runs, remote_branch=NEW)
        self.assertEqual(status, 'failed')
        self.assertEqual(
            error,
            (
                'delivery',
                f'GitHub already has a branch named {NEW}. Pick another name.',
                'name_taken',
                '',
            ),
        )
        self.assertFalse([c for c in calls if 'push' in c])

    def test_a_name_github_has_for_these_same_commits_goes_ahead(self):
        def runs(argv):
            if 'ls-remote' in argv:
                return _done(f'aaaa\trefs/heads/{NEW}\n')
            if 'rev-parse' in argv:
                return _done('aaaa\n')
            return _done('https://github.com/o/r/pull/9')

        (status, _, _, _), calls = self._deliver(runs, remote_branch=NEW)
        self.assertEqual(status, 'done')
        self.assertTrue([c for c in calls if 'push' in c])

    def test_without_a_new_name_the_branch_is_pushed_as_itself(self):
        (_, _, _, _), calls = self._deliver(lambda argv: _done('https://github.com/o/r/pull/1'))
        self.assertEqual(next(c for c in calls if 'push' in c)[-1], OLD)

    def test_a_refused_push_says_what_kind_of_refusal_and_what_github_said(self):
        def runs(argv):
            if 'push' in argv:
                return subprocess.CompletedProcess(
                    argv,
                    1,
                    '',
                    HOOK.replace('feat/add-height-70px-and-min-height-70px-to-t-j5', NEW),
                )
            return _done()

        (status, _, error, _), _ = self._deliver(runs, remote_branch=NEW)
        self.assertEqual(status, 'failed')
        self.assertEqual(error[0], 'delivery')
        self.assertIn(f'git push of {NEW} failed', error[1])
        self.assertEqual(error[2], 'branch_refused')
        self.assertIn(f'Branch name "{NEW}" is not allowed.', error[3])

    def test_a_pull_request_that_did_not_open_is_its_own_kind(self):
        def runs(argv):
            if argv[:3] == ['gh', 'pr', 'view']:
                return subprocess.CompletedProcess(argv, 1, '', '')
            if argv[:3] == ['gh', 'pr', 'create']:
                return subprocess.CompletedProcess(argv, 1, '', "GraphQL: Head sha can't be blank")
            return _done()

        (status, _, error, _), _ = self._deliver(runs)
        self.assertEqual(
            (status, error[2], error[3]),
            ('failed', 'pull_request', "GraphQL: Head sha can't be blank"),
        )


class DeliverOpCarriesTheNewNameTests(unittest.TestCase):
    def _run(self, delivered, op, local=(OLD,), renamed=(True, '')):
        posted, calls = [], []

        def deliver(**kwargs):
            calls.append(kwargs)
            return delivered

        with (
            mock.patch.object(
                main, '_fetch_credentials', return_value={'github_token': 't', 'github_repo': 'o/r'}
            ),
            mock.patch.object(main, 'apply_claude_auth'),
            mock.patch.object(main._delivery_mod, 'deliver_to_github', deliver),
            mock.patch.object(
                main, '_post_merge_op_result', lambda b, h, sid, o, res: posted.append(res)
            ),
            mock.patch.object(main, 'LOCAL_REPO', '/tmp/the-folder'),
            mock.patch.object(redeliver, '_rename_local', return_value=renamed) as rename,
            mock.patch.object(redeliver, '_has_branch', lambda _d, name: name in local),
            mock.patch('subprocess.run'),
        ):
            main._run_merge_op_cell(op, 'rt', 'http://x', {})
        return posted, calls, rename

    def test_a_renamed_delivery_pushes_to_the_new_name_and_renames_the_local_branch(self):
        posted, calls, rename = self._run(
            ('done', [], None, 'https://github.com/o/r/pull/9'), {**OP, 'deliver_as': NEW}
        )
        self.assertEqual(calls[0]['remote_branch'], NEW)
        rename.assert_called_once_with('/tmp/the-folder', OLD, NEW)
        self.assertEqual(
            posted,
            [
                {
                    'outcome': 'delivered',
                    'pr_url': 'https://github.com/o/r/pull/9',
                    'delivered_as': NEW,
                    'deliver_as': NEW,
                }
            ],
        )

    def test_a_refusal_reports_its_kind_and_text_and_renames_nothing(self):
        err = (
            'delivery',
            f'git push of {NEW} failed: x',
            'branch_refused',
            'Branch name is not allowed.',
        )
        posted, _, rename = self._run(('failed', [err[1]], err, ''), {**OP, 'deliver_as': NEW})
        rename.assert_not_called()
        self.assertEqual(posted[0]['failure_kind'], 'branch_refused')
        self.assertEqual(posted[0]['server_text'], 'Branch name is not allowed.')

    def test_pushed_under_the_new_name_but_no_pull_request_still_takes_the_name(self):
        err = ('delivery', 'PR delivery produced no PR: x', 'pull_request', 'GraphQL: no')
        posted, _, rename = self._run(('failed', [err[1]], err, ''), {**OP, 'deliver_as': NEW})
        rename.assert_called_once_with('/tmp/the-folder', OLD, NEW)
        self.assertEqual(
            (posted[0]['outcome'], posted[0]['failure_kind'], posted[0]['delivered_as']),
            ('failed', 'pull_request', NEW),
        )

    def test_a_local_branch_already_using_the_name_stops_it_before_the_push(self):
        posted, calls, rename = self._run(
            ('done', [], None, 'x'), {**OP, 'deliver_as': NEW}, local=(OLD, NEW)
        )
        self.assertEqual(calls, [])
        rename.assert_not_called()
        self.assertEqual(
            posted[0],
            {
                'outcome': 'failed',
                'failure_kind': 'name_taken',
                'note': f'A branch named {NEW} already exists on this computer. Pick another name.',
                'deliver_as': NEW,
            },
        )

    def test_a_branch_renamed_by_an_attempt_whose_result_was_lost_is_pushed_as_itself(self):
        posted, calls, rename = self._run(
            ('done', [], None, 'https://github.com/o/r/pull/9'),
            {**OP, 'deliver_as': NEW},
            local=(NEW,),
        )
        self.assertEqual((calls[0]['branch'], calls[0]['remote_branch']), (NEW, ''))
        rename.assert_not_called()
        self.assertEqual(posted[0]['delivered_as'], NEW)

    def test_a_local_rename_that_fails_is_not_reported_delivered(self):
        posted, _, _ = self._run(
            ('done', [], None, 'https://github.com/o/r/pull/9'),
            {**OP, 'deliver_as': NEW},
            renamed=(False, 'fatal: cannot lock ref'),
        )
        self.assertEqual(posted[0]['outcome'], 'failed')
        self.assertNotIn('delivered_as', posted[0])
        self.assertIn('fatal: cannot lock ref', posted[0]['note'])

    def test_every_result_echoes_the_name_it_was_claimed_with(self):
        posted, _, _ = self._run(('done', [], None, 'https://github.com/o/r/pull/9'), dict(OP))
        self.assertEqual(posted[0]['deliver_as'], '')

    def test_the_echo_reaches_the_server_and_a_result_without_one_sends_none(self):
        sent = []
        with mock.patch.object(main, '_post_with_retry', lambda url, json, **_: sent.append(json)):
            main._post_merge_op_result('http://x', {}, 5, 'deliver', {'deliver_as': NEW})
            main._post_merge_op_result('http://x', {}, 5, 'sync', {'outcome': 'synced'})
        self.assertEqual(sent[0]['deliver_as'], NEW)
        self.assertNotIn('deliver_as', sent[1])

    def test_the_runner_says_it_can_deliver_under_a_new_name(self):
        self.assertIn('deliver-as', main.RUNNER_CAPS)


def _git(d, *a):
    return subprocess.run(['git', '-C', d, *a], capture_output=True, text=True, check=True)


class RenameLocalTests(unittest.TestCase):
    """Real git: the branch a run's worktree has checked out takes the new name too."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='rename-local-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, 'repo')
        subprocess.run(['git', 'init', '-q', '-b', 'main', self.repo], check=True)
        _git(self.repo, 'config', 'user.email', 'r@l')
        _git(self.repo, 'config', 'user.name', 'r')
        _git(self.repo, 'commit', '-q', '--allow-empty', '-m', 'base')
        _git(self.repo, 'branch', OLD)
        self.tip = _git(self.repo, 'rev-parse', OLD).stdout.strip()

    def _branches(self):
        return set(_git(self.repo, 'branch', '--format=%(refname:short)').stdout.split())

    def test_a_plain_branch_is_renamed(self):
        self.assertEqual(redeliver._rename_local(self.repo, OLD, NEW), (True, ''))
        self.assertEqual(self._branches(), {'main', NEW})
        self.assertEqual(_git(self.repo, 'rev-parse', NEW).stdout.strip(), self.tip)

    def test_a_branch_checked_out_in_a_worktree_ends_up_under_the_new_name(self):
        _git(self.repo, 'worktree', 'add', '-q', os.path.join(self.tmp, 'wt'), OLD)
        redeliver._rename_local(self.repo, OLD, NEW)
        self.assertIn(NEW, self._branches())
        self.assertEqual(_git(self.repo, 'rev-parse', NEW).stdout.strip(), self.tip)

    def test_an_existing_branch_is_never_overwritten(self):
        _git(self.repo, 'commit', '-q', '--allow-empty', '-m', 'theirs')
        _git(self.repo, 'branch', NEW)
        theirs = _git(self.repo, 'rev-parse', NEW).stdout.strip()
        ok, said = redeliver._rename_local(self.repo, OLD, NEW)
        self.assertFalse(ok)
        self.assertTrue(said)
        self.assertEqual(_git(self.repo, 'rev-parse', NEW).stdout.strip(), theirs)
        self.assertTrue(redeliver._has_branch(self.repo, OLD))
        self.assertFalse(redeliver._has_branch(self.repo, 'nope'))


class CompletionCarriesTheKindTests(unittest.TestCase):
    def test_the_completion_payload_names_the_kind_and_githubs_words(self):
        sent = []
        batch = mock.Mock(errors={}, files={}, logs={}, recalled={})
        with (
            mock.patch.object(
                main, '_post_with_retry', lambda url, json, **_: sent.append(json) or True
            ),
            mock.patch.object(main, 'ORCHESTRATOR', 'python'),
        ):
            main._report_mod.report_jobs(
                job_ids=[1],
                ticket_ids=['S5-001'],
                status='failed',
                batch_result=batch,
                delivery_error=('delivery', 'git push failed', 'branch_refused', 'Not allowed.'),
                delivery_notes=[],
                pr_url='',
                recalled={},
                log_text='',
                python_logs={},
                base_url='http://x',
                headers={},
            )
        self.assertEqual(sent[0]['delivery_failure_kind'], 'branch_refused')
        self.assertEqual(sent[0]['delivery_server_text'], 'Not allowed.')


if __name__ == '__main__':
    unittest.main()
