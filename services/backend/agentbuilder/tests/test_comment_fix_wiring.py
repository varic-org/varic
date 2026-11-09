"""R41 wiring: what the run endpoint, the node config and the seed have to agree on.

The optional trigger_payload the run endpoint threads through; the launch node's
bindable delivery.base_branch (the staging branch is cut from the FETCHED PR head, in
both the dict and the JSON-string shape the builder template stores); the seeded
definition's on_failure contract; and the reply action's refusal to claim a fix was
addressed when nothing landed."""

import json

from django.test import TestCase

from devtools.models import DevToolsTicket

from ..comment_fix_harness import _Base, _gh
from ..contracts import NodeContext
from ..models import WorkflowDefinition, WorkflowRun
from ..run_builder import ActionExec, run_definition


class RunEndpointPayloadTests(_Base):
    """POST /definitions/{id}/run/ threads an optional trigger_payload through."""

    def _trigger_only(self):
        return WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[{'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}}],
            edges=[],
        )

    def test_payload_reaches_trigger_output(self):
        d = self._trigger_only()
        self.client.force_login(self.user)
        resp = self.client.post(
            f'/api/agent/workflow/definitions/{d.id}/run/',
            data=json.dumps({'trigger_payload': {'pr_number': 8}}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        run = WorkflowRun.objects.get(id=resp.json()['id'])
        self.assertEqual(run.trigger_payload, {'pr_number': 8, 'via': 'test-run'})
        self.assertEqual(run.node_runs.get(node_id='start').outputs['pr_number'], 8)

    def test_no_body_still_runs_as_test_run(self):
        d = self._trigger_only()
        self.client.force_login(self.user)
        resp = self.client.post(
            f'/api/agent/workflow/definitions/{d.id}/run/',
            data='{}',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        run = WorkflowRun.objects.get(id=resp.json()['id'])
        self.assertEqual(run.trigger_payload, {'via': 'test-run'})


class DeliveryBindingTests(_Base):
    """The launch node's delivery.base_branch is bindable — the staging branch is
    cut FROM the fetched PR head, not from the project default."""

    def test_base_branch_binds_to_fetched_head(self):
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'fetch',
                    'type': 'read',
                    'config': {'cfg': {'integration': 'github', 'capability': 'pr.comments'}},
                },
                {
                    'id': 'fix',
                    'type': 'launch_run',
                    'config': {
                        'cfg': {
                            'objective': 'x',
                            'delivery': {
                                'mode': 'branch',
                                'base_branch': '{{ fetch.head_branch }}',
                            },
                        }
                    },
                },
            ],
            edges=[{'source': 'start', 'target': 'fetch'}, {'source': 'fetch', 'target': 'fix'}],
        )
        with _gh():
            run = run_definition(
                d, owner=self.user, project=self.project, trigger_payload={'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        session = ticket.stream
        self.assertEqual(session.delivery_mode, 'branch')
        self.assertEqual(session.delivery_base_branch, 'feature-x')  # the resolved binding
        self.assertEqual(session.base_branch, f'runner/feat/x-wf{run.id}-1')

    def test_base_branch_binds_inside_a_json_string_delivery(self):
        """The builder template stores cfg.delivery as a JSON STRING with the
        {{ }} token embedded — inline substitution + _parse_delivery must yield
        the same resolved base as the dict shape (the seed's)."""
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf-str',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'fetch',
                    'type': 'read',
                    'config': {'cfg': {'integration': 'github', 'capability': 'pr.comments'}},
                },
                {
                    'id': 'fix',
                    'type': 'launch_run',
                    'config': {
                        'cfg': {
                            'objective': 'x',
                            'delivery': '{"mode": "branch", "base_branch": "{{ fetch.head_branch }}"}',
                        }
                    },
                },
            ],
            edges=[{'source': 'start', 'target': 'fetch'}, {'source': 'fetch', 'target': 'fix'}],
        )
        with _gh():
            run = run_definition(
                d, owner=self.user, project=self.project, trigger_payload={'pr_number': 8}
            )
        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        ticket = DevToolsTicket.objects.get(id=f'WF-{run.id}-1')
        self.assertEqual(ticket.stream.delivery_base_branch, 'feature-x')


class SeedFixDemoTests(TestCase):
    """The seeded definition and the classify constant stay honest."""

    def test_replyinvalid_seed_continues_on_failure(self):
        from agentbuilder.management.commands.seed_fix_demo import _NODES

        ri = next(n for n in _NODES if n['id'] == 'replyinvalid')
        self.assertEqual(ri['config']['cfg']['on_failure'], 'continue')


class ReplyGuardTests(_Base):
    def test_reply_refuses_without_a_landed_fix(self):
        ex = ActionExec(self.project, lambda cid: None)
        ctx = NodeContext(
            node_id='reply',
            node_type='action',
            config={
                'integration': 'github',
                'capability': 'reply_comment',
                'input': {'landed': False},
            },
            inputs={},
        )
        with self.assertRaises(ValueError):
            ex.run(ctx)
