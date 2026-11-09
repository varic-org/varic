"""The concurrent-run guard: one EXECUTING run per (workflow, PR).

Split out of the cloud-degradation family, which is about a run degrading HONESTLY
once it starts. This is about a run not starting twice — a different question, and the
only one here that is not a degradation.

Reuses that family's `_Base` fixture from its leaf harness (a project, a credential-free
user and a findings-declaring skill); `_Base` carries no test methods of its own, so
importing it here runs nothing twice.
"""

from ..cloud_degradation_harness import _Base
from ..models import WorkflowDefinition, WorkflowRun
from ..run_builder import ConcurrentRunRefused


class ConcurrentRunGuardTests(_Base):
    """Re-entrancy: the server refuses a second EXECUTING run of the same workflow
    against the same PR.

    The UI disables ▶ Run while a run is live, but that is per-tab state read from a
    listing that does not poll — a second tab fires again and the PR is reviewed twice.
    Only the server sees every caller, so the guard has to live here.
    """

    def _wf(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}}],
            edges=[],
        )

    def _live(self, d, pr_number, status=WorkflowRun.Status.RUNNING):
        return WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            definition=d,
            status=status,
            trigger_payload={'pr_number': pr_number},
        )

    def test_second_run_against_the_same_pr_is_refused(self):
        d = self._wf()
        self._live(d, 42)
        with self.assertRaises(ConcurrentRunRefused) as ctx:
            self._run(d, {'pr_number': 42})
        self.assertIn('already running against PR #42', str(ctx.exception))

    def test_a_different_pr_still_runs(self):
        """A pr.opened workflow must stay free to review two PRs that open together."""
        d = self._wf()
        self._live(d, 42)
        run = self._run(d, {'pr_number': 43})
        self.assertIsNotNone(run.id)

    def test_a_parked_run_does_not_block_forever(self):
        """AWAITING_APPROVAL is waiting on a HUMAN. Blocking every future run until
        someone settles it would be a trap, so only RUNNING guards."""
        d = self._wf()
        self._live(d, 42, status=WorkflowRun.Status.AWAITING_APPROVAL)
        run = self._run(d, {'pr_number': 42})
        self.assertIsNotNone(run.id)

    def test_a_finished_run_does_not_block(self):
        d = self._wf()
        self._live(d, 42, status=WorkflowRun.Status.DONE)
        self.assertIsNotNone(self._run(d, {'pr_number': 42}).id)

    def test_runs_with_no_pr_target_are_not_guarded(self):
        """Cron/Slack runs carry no PR. Refusing an overlapping tick is a separate
        product decision — this guard must not make it silently."""
        d = self._wf()
        WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            definition=d,
            status=WorkflowRun.Status.RUNNING,
            trigger_payload={'via': 'cron'},
        )
        self.assertIsNotNone(self._run(d, {'via': 'cron'}).id)
