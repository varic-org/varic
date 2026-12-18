"""A workstream's tickets land on the workstream's own branch, on every worker.

Cloud worker boxes never set the old VARIC_BASE_BRANCH switch (default off), so a workstream
ticket pushed a per-job `feat/<title>-j10` branch that the repo's branch-name rule refused,
while "Where is my code" named the workstream's branch.

Run: cd services && python3 -m unittest runner.tests.test_workstream_branch
"""

from runner import main
from runner.tests.test_domain_tag_wiring import _CellHarness

TITLE = ['Increase the login button height']


class WorkstreamBranchTest(_CellHarness):
    def _branch(self, data):
        self._drive({'job_ids': [10], 'ticket_ids': ['T-1'], 'ticket_titles': TITLE, **data})
        return main._implement_batch.call_args.args[2]

    def test_the_workstreams_branch_is_used_with_no_setting(self):
        branch = 'feat/UF-14675-login-button-height'
        self.assertEqual(self._branch({'base_branch': branch}), branch)

    def test_a_claim_without_one_gets_a_per_job_branch(self):
        self.assertEqual(self._branch({}), 'feat/increase-the-login-button-height-j10')
