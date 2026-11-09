"""Stop-workflow (cancel) tests: the cancel endpoint + the engine's cooperative
between-node check.

Cancelled is TERMINAL + HONEST (R12): it never presents as succeeded, resume
paths skip it, and a real terminal status is never overwritten (409 instead).
A run parked on a coding launch is CANCEL-AND-DETACH: its pending callback
expires so the finishing coding Run cannot resume the workflow; the child Run
keeps running and may still deliver its PR/branch.
"""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from devtools.models import DevToolsTicket, Run, RunJob, RunnerToken

from ..fixtures import project_for
from ..models import NodeRun, WorkflowDefinition, WorkflowRun, WorkflowRunCallback
from ..run_builder import run_definition
from ..tasks import resume_workflow_from_run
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
        """trigger -> launch_run -> propose: parks at the launch node with a PENDING callback."""
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {}},
                {
                    'id': 'launch',
                    'type': 'launch_run',
                    'config': {'cfg': {'objective': 'Fix the login bug'}},
                },
                {'id': 'after', 'type': 'propose', 'config': {}},
            ],
            edges=[
                {'source': 'start', 'target': 'launch'},
                {'source': 'launch', 'target': 'after'},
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


class CancelParkedLaunchTests(_Base):
    def test_cancel_parked_launch_detaches(self):
        wf_run = self._parked_workflow()
        resp = self._cancel(wf_run.id)
        self.assertEqual(resp.status_code, 200)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.CANCELLED)
        launch = wf_run.node_runs.get(node_id='launch')
        self.assertEqual(launch.status, NodeRun.Status.SKIPPED)
        cb = WorkflowRunCallback.objects.get(workflow_run=wf_run)
        self.assertEqual(cb.state, WorkflowRunCallback.State.EXPIRED)
        self.assertIsNotNone(cb.fired_at)

    def test_resume_after_cancel_is_a_noop(self):
        """The coding run finishing later must not resurrect a stopped workflow."""
        wf_run = self._parked_workflow()
        self._cancel(wf_run.id)
        ticket = DevToolsTicket.objects.get(id=f'WF-{wf_run.id}-1')
        run = Run.objects.create(
            owner=self.user,
            project=self.project,
            status=Run.Status.DONE,
            pr_url='https://github.com/o/r/pull/7',
        )
        RunJob.objects.create(
            run=run, ticket=ticket, owner=self.user, project=self.project, status=RunJob.Status.DONE
        )
        result = resume_workflow_from_run(run.id)
        self.assertIn('resumed 0', result)
        wf_run.refresh_from_db()
        self.assertEqual(wf_run.status, WorkflowRun.Status.CANCELLED)
        self.assertFalse(
            wf_run.node_runs.filter(node_id='after', status=NodeRun.Status.DONE).exists()
        )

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
    is executing, THEN the node creates a fresh PENDING callback (as launch_run
    does) and parks. The park must not resurrect the run, and the fresh callback —
    which the endpoint could not see — must end EXPIRED."""

    def __init__(self, user, project):
        self.user = user
        self.project = project

    def run(self, ctx):
        WorkflowRun.objects.filter(
            id=ctx.run.id,
            status__in=WorkflowRun.NON_TERMINAL_STATUSES,
        ).update(status=WorkflowRun.Status.CANCELLED)
        ticket = DevToolsTicket.objects.create(
            id='T-race',
            project=self.project,
            owner=self.user,
            status='in_progress',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        WorkflowRunCallback.objects.create(workflow_run=ctx.run, node_id=ctx.node_id, ticket=ticket)
        raise PauseSignal([{'summary': 'waiting on coding run'}])


class TerminalRaceTests(_Base):
    """Cancel is terminal in BOTH directions: the endpoint never overwrites a
    settled run (409, tested above) and the engine never overwrites a cancel
    that landed mid-node — park, finalize, and resume are all conditional."""

    def test_cancel_during_parking_node_does_not_resurrect(self):
        run = run_workflow(
            node_registry={'x': _CancelThenPark(self.user, self.project)},
            owner=self.user,
            project=self.project,
            nodes=[{'id': 'a', 'type': 'x', 'config': {}}],
            edges=[],
        )
        self.assertEqual(run.status, WorkflowRun.Status.CANCELLED)
        self.assertEqual(run.node_runs.get(node_id='a').status, NodeRun.Status.SKIPPED)
        cb = WorkflowRunCallback.objects.get(workflow_run=run)
        self.assertEqual(cb.state, WorkflowRunCallback.State.EXPIRED)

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
