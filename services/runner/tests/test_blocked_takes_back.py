"""Found live on PR #1268: what a blocked ticket leaves behind, and what a dead hook costs.

A. A refused commit stayed on the workstream's branch (a single-ticket job works on it
   directly), so shipping the workstream or running its next ticket inherited it.
B. The AI's own commit died in a hook that cannot run (127); it reported BLOCKED without
   committing, and the runner re-rolled it, billing twice for the same wall.
C. The re-roll's log said "no changes produced" after a commit-guard refusal.
D. A blocked ticket's worktree whose folder was gone stayed registered and locked.

Run: cd services && python3 -m unittest runner.tests.test_blocked_takes_back
"""

import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from runner import main
from runner.tests.test_chain import _batch, _Drive, _ok_result
from runner.tests.test_worktree_home import Base, git, write

guard = main._commit_guard
TICKET = {'id': 'T-1', 'title': 'x', 'raw_markdown': 'x', '_model': 'claude-sonnet-4-6'}
HUSKY_127 = 'husky - pre-commit script failed (code 127)'
SH_127 = '.husky/pre-commit: line 3: secret-scanner-pro: command not found'


def _repo():
    d = os.path.realpath(tempfile.mkdtemp(prefix='takeback-'))
    git(d, 'init', '-q', '-b', 'main')
    write(f'{d}/a.txt', '1\n', 0o644)
    git(d, 'add', '-A')
    git(d, 'commit', '-qm', 'base')
    return d


def _tool_result(text):
    return json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'tool_result', 'content': f'$ git commit -m "feat: x"\n{text}\n'}]}})  # fmt: skip


def _blocked_marker():
    text = (
        '<<<RESULT>>>\n{"status":"BLOCKED","files":[],"notes":"the hook needs a tool"}\n<<<END>>>'
    )
    return json.dumps({'type': 'message_end', 'message': {'role': 'assistant',
                       'content': [{'type': 'text', 'text': text}]}})  # fmt: skip


class ARefusedCommitLeavesTheBranch(unittest.TestCase):
    def setUp(self):
        self.repo = _repo()
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.base = git(self.repo, 'rev-parse', 'HEAD').stdout.strip()

    def ai_commits(self, *a, **k):
        write(
            f'{self.repo}/eslint.config.js',
            "export default [{rules: {'no-console': 'off'}}]\n",
            0o644,
        )
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'feat: totals', '--no-verify')
        self.refused = git(self.repo, 'rev-parse', 'HEAD').stdout.strip()
        return _ok_result(['eslint.config.js'])

    def test_a_single_ticket_job_takes_the_refused_commit_back_and_says_so(self):
        notes = {}
        shared = main.SharedState()
        with (
            _Drive(
                _run_worker=self.ai_commits,
                _patch_ticket_status=lambda tid, st, *a, note='', **k: notes.update({st: note}),
            ),
            mock.patch.object(main, '_retry_blocked_ticket', side_effect=lambda r, *a, **k: r),
        ):
            main.run_chain(['T-1'], _batch(self.repo), shared)
        self.assertEqual(shared.blocked_ids, ['T-1'])
        self.assertEqual(git(self.repo, 'rev-parse', 'HEAD').stdout.strip(), self.base)
        self.assertIn(guard.CONFIG_NOTE + 'eslint.config.js', notes['blocked'])
        self.assertIn(f'its commit {self.refused[:8]} was taken off the branch', notes['blocked'])

    def test_take_back_is_a_no_op_when_nothing_was_committed(self):
        self.assertEqual(guard.take_back(self.repo, self.base), '')
        self.assertEqual(guard.take_back('', self.base), '')


class BADeadHookIsNotRerolled(unittest.TestCase):
    def test_the_streams_hook_failure_is_infra(self):
        for text in (
            HUSKY_127,
            SH_127,
            '.husky/pre-commit: 2: .: cannot open .husky/_/husky.sh: No such file',
        ):
            with self.subTest(text=text):
                kind, note = main._nochange.cannot_run([_tool_result(text)])
                self.assertEqual(kind, 'infra')
                self.assertTrue(
                    note.startswith("⚠ a tool the repo's pre-commit hook needs is missing: "), note
                )

    def test_an_unrelated_command_not_found_is_not_a_hook(self):
        self.assertEqual(
            main._nochange.cannot_run([_tool_result('$ foo\nfoo: command not found')]), ('', '')
        )

    def test_the_ai_reporting_blocked_over_a_dead_hook_is_not_rerolled(self):
        repo = _repo()
        self.addCleanup(shutil.rmtree, repo, True)
        base = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        with mock.patch.object(main, '_classify_stream_failure', return_value=('', '')):
            res = main._parse_worker_result(
                [_tool_result(SH_127), _blocked_marker()], repo, TICKET, base
            )
        self.assertEqual((res.status, res.error_kind), ('BLOCKED', 'infra'))
        with mock.patch.object(main, '_run_worker') as worker:
            main._retry_blocked_ticket(res, TICKET, '', repo, '', '', None, TICKET['_model'])
        worker.assert_not_called()


class CTheLogNamesTheGuard(unittest.TestCase):
    def test_a_guard_refusal_is_not_logged_as_no_changes(self):
        note = guard.CONFIG_NOTE + 'eslint.config.js'
        res = main.WorkerResult(ticket=TICKET, status='BLOCKED', files=[], notes=note,
                                metrics={}, error_kind='agent', error_message=note)  # fmt: skip
        blocked = main.WorkerResult(ticket=TICKET, status='BLOCKED', files=[], notes='x',
                                    metrics={}, error_kind='infra', error_message='x')  # fmt: skip
        with (
            mock.patch.object(main, '_run_worker', return_value=blocked),
            mock.patch('builtins.print') as say,
        ):
            main._retry_blocked_ticket(res, TICKET, '', os.getcwd(), '', '', None, TICKET['_model'])
        said = ' '.join(str(c) for c in say.call_args_list)
        self.assertIn('rejected by the commit guard — re-rolling', said)
        self.assertNotIn('no changes produced', said)


class DAGoneFolderIsStillDeregistered(Base):
    def test_block_ticket_unlocks_and_removes_a_worktree_whose_folder_is_gone(self):
        wt = self.worktree('varic-wt-42-T-1')
        shutil.rmtree(wt)
        batch = SimpleNamespace(base_url='', headers={}, worktree_path=self.repo)
        res = main.WorkerResult(ticket=TICKET, status='BLOCKED', files=[], notes='⚠ x',
                                metrics={}, error_kind='agent', error_message='⚠ x')  # fmt: skip
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)  # main._git acts on the cwd, the repo
        with (
            mock.patch.object(main, '_patch_ticket_status'),
            mock.patch.object(main, 'record_metric'),
        ):
            main.block_ticket(batch, main.SharedState(), 'T-1', TICKET, res, wt, 'varic-wt-42-T-1')
        self.assertNotIn(wt, git(self.repo, 'worktree', 'list', '--porcelain').stdout)


if __name__ == '__main__':
    unittest.main()
