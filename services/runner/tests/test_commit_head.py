"""The commit messages the runner writes start with the workspace's head off the claim.

The control plane renders `commit_prefix` (ticket id → head) at claim; the runner stamps it on
each ticket and writes `<head> <subject>`. No head → `ticket <id>: <subject>`, byte for byte
what every run wrote before. A worker is not ORDERED to commit when there is a head: the
runner commits for it, so the head cannot be paraphrased away.

    PYTHONPATH=services python -m unittest runner.tests.test_commit_head -v
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from runner import main
from runner.pr_naming import commit_message

fastpath = main._fastpath_mod

TICKET = {'id': 'S1-001', 'agent': 'codezilla', 'what_to_do': 'Fix login\nmore', 'title': ''}


class CommitMessageTests(unittest.TestCase):
    def test_no_head_is_todays_message(self):
        self.assertEqual(commit_message(TICKET), 'Fix login')
        self.assertEqual(commit_message(TICKET, 'fast-path'), 'fast-path')

    def test_the_claims_head_leads(self):
        ticket = {**TICKET, '_commit_prefix': 'UF-12 fix:'}
        self.assertEqual(commit_message(ticket), 'UF-12 fix: Fix login')

    def test_a_skewed_head_is_coerced_not_trusted(self):
        self.assertEqual(commit_message({**TICKET, '_commit_prefix': 7}), '7 Fix login')
        self.assertEqual(commit_message({**TICKET, '_commit_prefix': None}), 'Fix login')


class RunnerWritesTheHeadTests(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.TemporaryDirectory()
        self.addCleanup(self.repo.cleanup)
        self.git('init', '-q')
        self.git('commit', '--allow-empty', '-m', 'base')
        with open(os.path.join(self.repo.name, 'a.txt'), 'w') as f:
            f.write('x\n')

    def git(self, *a):
        return subprocess.run(
            ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a],
            cwd=self.repo.name, check=True, capture_output=True, text=True,
        ).stdout  # fmt: skip

    def test_commit_on_behalf_starts_with_the_head(self):
        self.assertTrue(
            main._commit_uncommitted_work(
                self.repo.name, {**TICKET, '_commit_prefix': 'UF-12 fix:'}
            )
        )
        self.assertEqual(self.git('log', '-1', '--format=%s').strip(), 'UF-12 fix: Fix login')

    def test_the_fast_path_commit_starts_with_the_head(self):
        def git(args, check=False):
            return subprocess.run(
                ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
                capture_output=True,
                text=True,
            )

        ticket = {**TICKET, '_commit_prefix': 'UF-12 fix:'}
        with (
            mock.patch.object(main, '_git', side_effect=git),
            mock.patch.object(main, 'run_model', return_value=mock.Mock(lines=[])),
            mock.patch.object(main, 'assistant_text_for', return_value='ops'),
            mock.patch.object(main, '_metrics_for', return_value={}),
            mock.patch.object(main._degenerate, 'answer_failure', return_value=''),
            mock.patch.object(fastpath, '_parse_fast_path_ops', return_value=[{'op': 'x'}]),
            mock.patch.object(fastpath, '_apply_fast_path_ops', return_value=True),
        ):
            try:
                fastpath._run_fast_path(ticket, self.repo.name, [], 'claude-sonnet-4-6', {})
            except Exception:  # noqa: BLE001 -- only the commit it made is under test
                pass
        self.assertEqual(self.git('log', '-1', '--format=%s').strip(), 'UF-12 fix: codezilla')


class WorkerIsNotOrderedToCommitAHeadTests(unittest.TestCase):
    def test_a_head_means_the_runner_commits(self):
        prompt = main._worker_prompt({**TICKET, '_commit_prefix': 'UF-12 fix:'}, '')
        self.assertIn('Do NOT run git commit', prompt)

    def test_no_head_keeps_the_order_to_commit(self):
        self.assertIn('Commit your work:', main._worker_prompt(TICKET, ''))


class TheClaimReachesTheTicketTests(unittest.TestCase):
    def test_implement_batch_stamps_each_tickets_head(self):
        seen = {}

        def record(chain, batch, shared):
            seen.update({tid: batch.tickets[tid].get('_commit_prefix') for tid in chain})

        with (
            mock.patch.object(main, '_fetch_tickets', return_value={'S1-001': dict(TICKET)}),
            mock.patch.object(main, 'run_chain', new=record),
        ):
            main._implement_batch(
                ticket_ids=['S1-001'], worktree_path='/tmp/varic-worktree-test', branch='b',
                run_db=None, first_job_id=1, base_url='http://control-plane.invalid', token='t',
                headers={}, job_ids=[1], commit_prefix={'S1-001': 'UF-12 fix:'},
                model_config=main._harness_to_config(
                    {'worker_model': 'gpt-5.6-sol', 'review_model': 'gpt-5.6-sol'}
                ),
            )  # fmt: skip
        self.assertEqual(seen, {'S1-001': 'UF-12 fix:'})

    def test_the_runner_advertises_it(self):
        self.assertIn('commit-prefix', main.RUNNER_CAPS)


if __name__ == '__main__':
    unittest.main()
