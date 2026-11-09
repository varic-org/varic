"""The per-ticket worktree dir is named off the JOB ID, not off the branch string.

`_implement_batch` used to recover the job number by splitting the branch on '-' and
taking the last segment. That only ever worked because the branch happened to end in the
job id: in base-branch mode the branch comes STRAIGHT OFF THE CLAIM, so `runner/stream-7`
gave every job on lane 7 the same discriminator and two concurrent runs on that lane
raced for `/tmp/varic-wt-7-<tid>`. The claim carries `first_job_id` — the value being
reverse-engineered — three lines above the parse.

Nothing about a branch NAME may be load-bearing: a project is about to choose its own.

Run from services/:
    PYTHONPATH=services python -m unittest runner.tests.test_worktree_job_num -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402

TICKET = {
    'id': 'T-1',
    'agent': 'codezilla',
    'type': 'feature',
    'what_to_do': 'Add the thing',
    'raw_markdown': 'Add the thing',
}


class WorktreeDirIsKeyedOnTheJobId(unittest.TestCase):
    def _job_num_for(self, branch, job_id):
        """`batch.job_num` as chainsteps.prepare_ticket_workspace would receive it."""
        seen = {}

        def _record(chain, batch, shared):
            seen['job_num'] = batch.job_num

        with (
            mock.patch.object(main, '_fetch_tickets', return_value={'T-1': TICKET}),
            mock.patch.object(main, 'run_chain', new=_record),
        ):
            main._implement_batch(
                ticket_ids=['T-1'],
                worktree_path='/tmp/varic-worktree-test',
                branch=branch,
                run_db=None,
                first_job_id=job_id,
                base_url='http://control-plane.invalid',
                token='t',
                headers={},
                model_config=main._harness_to_config(
                    {'worker_model': 'gpt-5.6-sol', 'review_model': 'gpt-5.6-sol'}
                ),
                job_ids=[job_id],
            )
        return seen['job_num']

    def test_a_stream_lane_branch_does_not_decide_the_worktree(self):
        """The failing case in production: every job claimed onto lane 7 parsed out '7'."""
        self.assertEqual(self._job_num_for('runner/stream-7', 4211), '4211')

    def test_a_user_named_branch_does_not_decide_the_worktree(self):
        """FB-27 lanes work on a branch the USER owns — its shape is theirs, not ours."""
        self.assertEqual(self._job_num_for('release/2026-Q3', 88), '88')

    def test_the_legacy_job_branch_still_yields_the_job_id(self):
        """No behaviour change where the old parse happened to be right."""
        self.assertEqual(self._job_num_for('runner/job-42', 42), '42')
