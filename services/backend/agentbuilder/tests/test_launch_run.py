"""launch_run node: launch a coding Run, park the workflow, refuse human approval.

The node creates a queued devtools ticket + a WorkflowRunCallback (the correlation
record complete_job's resume task fires on), then raises PauseSignal — the run parks
at AWAITING_APPROVAL exactly like a gate, but approve_gate_endpoint must refuse to
settle it (it resumes from the runner's completion, never from a human click).
"""

import json

from django.contrib.auth import get_user_model
from django.test import TestCase

from devtools.factories import mkproject
from devtools.models import DevToolsTicket

from ..models import NodeRun, WorkflowDefinition, WorkflowRun, WorkflowRunCallback
from ..run_builder import run_definition


def _definition(project, owner, launch_cfg=None, trigger_first=True):
    """trigger → launch_run → propose (passthrough, must never run)."""
    nodes = [
        {'id': 'start', 'type': 'trigger', 'config': {}},
        {'id': 'launch', 'type': 'launch_run', 'config': {'cfg': launch_cfg or {}}},
        {'id': 'after', 'type': 'propose', 'config': {}},
    ]
    edges = [
        {'source': 'start', 'target': 'launch'},
        {'source': 'launch', 'target': 'after'},
    ]
    if not trigger_first:
        nodes = nodes[1:]
        edges = edges[1:]
    return WorkflowDefinition.objects.create(
        owner=owner, project=project, name='wf', nodes=nodes, edges=edges
    )


class LaunchRunNodeTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = mkproject(
            harness_id='claude', name='varic', owner=self.user, github_repo='o/r'
        )

    def test_launch_parks_run_and_creates_ticket_and_callback(self):
        d = _definition(self.project, self.user, launch_cfg={'objective': 'Fix the login bug'})
        run = run_definition(d, owner=self.user, project=self.project)

        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        self.assertEqual(ticket.status, DevToolsTicket.Status.QUEUED)
        self.assertEqual(ticket.what_to_do, 'Fix the login bug')

        cb = WorkflowRunCallback.objects.get(workflow_run=run)
        self.assertEqual(cb.state, WorkflowRunCallback.State.PENDING)
        self.assertEqual(cb.node_id, 'launch')
        self.assertEqual(cb.ticket_id, ticket.id)

        launch_nr = run.node_runs.get(node_id='launch')
        self.assertEqual(launch_nr.status, NodeRun.Status.AWAITING_APPROVAL)
        self.assertIn(ticket.id, launch_nr.outputs['proposals'][0]['summary'])
        # Nothing downstream ran while parked.
        self.assertFalse(run.node_runs.filter(node_id='after').exists())

    def test_objective_falls_back_to_upstream_text(self):
        d = _definition(self.project, self.user)
        run = run_definition(
            d,
            owner=self.user,
            project=self.project,
            trigger_payload={'text': 'Refactor the settings page'},
        )
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        self.assertEqual(ticket.what_to_do, 'Refactor the settings page')

    def test_missing_objective_fails_the_node_not_silently(self):
        d = _definition(self.project, self.user)  # no cfg, empty trigger payload
        run = run_definition(d, owner=self.user, project=self.project)
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('objective', run.error)
        self.assertEqual(DevToolsTicket.objects.count(), 0)
        self.assertEqual(WorkflowRunCallback.objects.count(), 0)

    def test_approve_endpoint_refuses_launch_run_park(self):
        d = _definition(self.project, self.user, launch_cfg={'objective': 'Do a thing'})
        run = run_definition(d, owner=self.user, project=self.project)
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)

        self.client.force_login(self.user)
        resp = self.client.post(
            f'/api/agent/workflow/runs/{run.id}/gate/approve/',
            data=json.dumps({'approved_indices': [0]}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        self.assertIn('coding run', resp.json()['detail'])
        # Still parked; callback untouched.
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        cb = WorkflowRunCallback.objects.get(workflow_run=run)
        self.assertEqual(cb.state, WorkflowRunCallback.State.PENDING)

    def test_second_launch_node_gets_sequential_ticket_id(self):
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf2',
            nodes=[
                {'id': 'a', 'type': 'launch_run', 'config': {'cfg': {'objective': 'First'}}},
            ],
            edges=[],
        )
        run = run_definition(d, owner=self.user, project=self.project)
        self.assertTrue(DevToolsTicket.objects.filter(id=f'WF-{run.id}-1').exists())
