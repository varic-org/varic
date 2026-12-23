"""Stop-workflow (cancel) tests: the cancel endpoint + the engine's cooperative
between-node check.

Cancelled is TERMINAL + HONEST (R12): it never presents as succeeded, resume
paths skip it, and a real terminal status is never overwritten (409 instead).
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from devtools.models import RunnerToken

from ..fixtures import project_for
from ..models import NodeRun, WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition
from ..workflow.executor import run_workflow
from ..workflow.gate import PauseSignal

BASE = '/api/agent/workflow'


class _Base(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project)
        self.client = Client()
        self.client.force_login(self.user)

    def _cancel(self, run_id):
        return self.client.post(f'{BASE}/runs/{run_id}/cancel/')

    def _running_run(self, status=WorkflowRun.Status.RUNNING):
        return WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            status=status,
            spec={'nodes': [{'id': 'start', 'type': 'trigger', 'config': {}}], 'edges': []},
        )

    def _parked_workflow(self):
        """trigger -> gate -> read: parks at the gate."""
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {}},
                {
                    'id': 'gate',
                    'type': 'gate',
                    'config': {'cfg': {'require_approval': 'true', 'input': 'Ship it?'}},
                },
                {'id': 'after', 'type': 'read', 'config': {'cfg': {}}},
            ],
            edges=[
                {'source': 'start', 'target': 'gate'},
                {'source': 'gate', 'target': 'after'},
            ],
        )
        wf_run = run_definition(d, owner=self.user, project=self.project)
        assert wf_run.status == WorkflowRun.Status.AWAITING_APPROVAL
        return wf_run


class CancelEndpointTests(_Base):
    def test_cancel_running_run(self):
        run = self._running_run()
        resp = self._cancel(run.id)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'cancelled')
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertIsNotNone(run.completed_at)

    def test_cancel_terminal_run_409_never_overwrites(self):
        for status in (
            WorkflowRun.Status.DONE,
            WorkflowRun.Status.FAILED,
            WorkflowRun.Status.REJECTED,
            WorkflowRun.Status.HANDLED,
            WorkflowRun.Status.CANCELLED,
        ):
            with self.subTest(status=status):
                run = self._running_run(status=status)
                resp = self._cancel(run.id)
                self.assertEqual(resp.status_code, 409)
                run.refresh_from_db()
                self.assertEqual(run.status, status)

    def test_other_user_gets_404(self):
        run = self._running_run()
        other = get_user_model().objects.create_user(username='other', password='pw')
        c = Client()
        c.force_login(other)
        self.assertEqual(c.post(f'{BASE}/runs/{run.id}/cancel/').status_code, 404)
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.RUNNING)


class CancelParkedTests(_Base):
    def test_cancel_parked_run_skips_the_parked_step(self):
        wf_run = self._parked_workflow()
        resp = self._cancel(wf_run.id)
        self.assertEqual(resp.status_code, 200)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.CANCELLED)
        self.assertEqual(wf_run.node_runs.get(node_id='gate').status, NodeRun.Status.SKIPPED)

    def test_gate_approve_409_on_cancelled_run(self):
        wf_run = self._parked_workflow()
        self._cancel(wf_run.id)
        resp = self.client.post(
            f'{BASE}/runs/{wf_run.id}/gate/approve/',
            data='{"approved_indices": [0]}',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)


class _CancelDuring:
    """Node executor that flips the run to cancelled mid-node — the same DB write the cancel endpoint does from another request."""

    def run(self, ctx):
        WorkflowRun.objects.filter(id=ctx.run.id).update(status=WorkflowRun.Status.CANCELLED)
        return {'ok': True}


class _Noop:
    def run(self, ctx):
        return {}


class CooperativeCancelTests(_Base):
    def test_engine_stops_at_the_next_node_boundary(self):
        run = run_workflow(
            node_registry={'x': _CancelDuring(), 'y': _Noop()},
            owner=self.user,
            project=self.project,
            nodes=[{'id': 'a', 'type': 'x', 'config': {}}, {'id': 'b', 'type': 'y', 'config': {}}],
            edges=[{'source': 'a', 'target': 'b'}],
        )
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertIsNotNone(run.completed_at)
        a = run.node_runs.get(node_id='a')
        b = run.node_runs.get(node_id='b')
        self.assertEqual(a.status, NodeRun.Status.DONE)
        self.assertEqual(b.status, NodeRun.Status.SKIPPED)


class _CancelThenPark:
    """The dangerous interleave: the cancel endpoint's write lands while this node
    is executing, THEN the node parks. The park must not resurrect the run."""

    def run(self, ctx):
        WorkflowRun.objects.filter(
            id=ctx.run.id,
            status__in=WorkflowRun.NON_TERMINAL_STATUSES,
        ).update(status=WorkflowRun.Status.CANCELLED)
        raise PauseSignal([{'summary': 'waiting'}])


class TerminalRaceTests(_Base):
    """Cancel is terminal in BOTH directions: the endpoint never overwrites a
    settled run (409, tested above) and the engine never overwrites a cancel
    that landed mid-node — park, finalize, and resume are all conditional."""

    def test_cancel_during_parking_node_does_not_resurrect(self):
        run = run_workflow(
            node_registry={'x': _CancelThenPark()},
            owner=self.user,
            project=self.project,
            nodes=[{'id': 'a', 'type': 'x', 'config': {}}],
            edges=[],
        )
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertEqual(run.node_runs.get(node_id='a').status, NodeRun.Status.SKIPPED)

    def test_cancel_in_finalize_gap_is_not_clobbered(self):
        """A cancel landing between the loop's last cooperative check and the
        final write must win — the finalize write is conditional, not
        check-then-act. _cancel_requested is pinned False to simulate the check
        having happened before the cancel landed."""
        with patch('agentbuilder.workflow.executor._cancel_requested', return_value=False):
            run = run_workflow(
                node_registry={'x': _CancelDuring()},
                owner=self.user,
                project=self.project,
                nodes=[{'id': 'a', 'type': 'x', 'config': {}}],
                edges=[],
            )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)

    def test_resume_conditional_loses_to_cancel(self):
        """A resume caller whose status guard passed just before the cancel
        landed must not revert CANCELLED to RUNNING."""
        wf_run = self._parked_workflow()
        stale = WorkflowRun.objects.get(id=wf_run.id)  # guard saw awaiting_approval
        self._cancel(wf_run.id)
        result = run_workflow(resume=stale, node_registry={})
        self.assertEqual(result.status, WorkflowRun.Status.CANCELLED)
        self.assertFalse(
            result.node_runs.filter(node_id='after').exclude(status=NodeRun.Status.SKIPPED).exists()
        )
