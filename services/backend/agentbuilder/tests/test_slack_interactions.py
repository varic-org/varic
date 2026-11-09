"""In-thread Approve/Reject: the interactions endpoint (signed, form-encoded
block_actions), the settle task (approve → resume / reject), and the post-park hook
that drops the buttons into the thread. Hermetic — SlackClient / response_url / the
gate-settle are patched."""

import hashlib
import hmac
import json
import time
import urllib.parse
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from devtools.factories import workspace_for
from devtools.models import Project

from ..models import Connection, NodeRun, WorkflowRun

SECRET = 'shhh'
BASE = '/api/agent/workflow'


def _sign(body: bytes, ts=None):
    ts = ts or str(int(time.time()))
    base = b'v0:' + ts.encode() + b':' + body
    return ts, 'v0=' + hmac.new(SECRET.encode(), base, hashlib.sha256).hexdigest()


def _block_action(action_id, run_id, response_url='https://slack/resp'):
    return {
        'type': 'block_actions',
        'response_url': response_url,
        'user': {'username': 'bob'},
        'actions': [{'action_id': action_id, 'value': str(run_id)}],
    }


class InteractionsEndpointTests(TestCase):
    def setUp(self):
        self.client = Client()

    def _post(self, payload_obj, sign=True):
        body = urllib.parse.urlencode({'payload': json.dumps(payload_obj)}).encode()
        headers = {}
        if sign:
            ts, sig = _sign(body)
            headers = {'HTTP_X_SLACK_REQUEST_TIMESTAMP': ts, 'HTTP_X_SLACK_SIGNATURE': sig}
        return self.client.post(
            f'{BASE}/webhook/slack/interactions/',
            data=body,
            content_type='application/x-www-form-urlencoded',
            **headers,
        )

    def test_missing_secret_503(self):
        import os

        with patch.dict('os.environ', {}, clear=False):
            os.environ.pop('VARIC_SLACK_SIGNING_SECRET', None)
            resp = self.client.post(
                f'{BASE}/webhook/slack/interactions/',
                data=b'x',
                content_type='application/x-www-form-urlencoded',
            )
        self.assertEqual(resp.status_code, 503)

    def test_bad_signature_401(self):
        with patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}):
            body = urllib.parse.urlencode({'payload': '{}'}).encode()
            resp = self.client.post(
                f'{BASE}/webhook/slack/interactions/',
                data=body,
                content_type='application/x-www-form-urlencoded',
                HTTP_X_SLACK_REQUEST_TIMESTAMP=str(int(time.time())),
                HTTP_X_SLACK_SIGNATURE='v0=bad',
            )
        self.assertEqual(resp.status_code, 401)

    def test_approve_click_enqueues_settle(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.tasks.process_slack_interaction') as task,
        ):
            resp = self._post(_block_action('slack_gate_approve', 42))
        self.assertEqual(resp.json(), {'ok': True})
        task.delay.assert_called_once()
        args = task.delay.call_args[0]
        self.assertEqual(args[0], 42)  # run_id
        self.assertTrue(args[1])  # approve=True

    def test_reject_click_enqueues_settle_false(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.tasks.process_slack_interaction') as task,
        ):
            self._post(_block_action('slack_gate_reject', 7))
        self.assertFalse(task.delay.call_args[0][1])  # approve=False

    def test_unknown_action_ignored(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.tasks.process_slack_interaction') as task,
        ):
            resp = self._post(_block_action('some_other_button', 1))
        self.assertIn('ignored', resp.json())
        task.delay.assert_not_called()


class ShowTechnicalDetailsButtonTests(TestCase):
    """The third button on the same rails. It settles nothing and spends nothing — it
    reveals text the run already produced — so it is deliberately NOT routed through the
    approval task, and it carries the channel and thread off the message it lives in
    because those are the fallback address when the response_url has expired."""

    def setUp(self):
        self.client = Client()

    def _click(self, value='7|respondreply'):
        payload = {
            'type': 'block_actions',
            'user': {'id': 'U1', 'username': 'ash'},
            'team': {'id': 'T1'},
            'channel': {'id': 'C1'},
            'message': {'ts': '11', 'thread_ts': '9'},
            'response_url': 'https://hooks/1',
            'actions': [{'action_id': 'slack_show_technical', 'value': value}],
        }
        body = urllib.parse.urlencode({'payload': json.dumps(payload)}).encode()
        ts, sig = _sign(body)
        with patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}):
            return self.client.post(
                f'{BASE}/webhook/slack/interactions/',
                data=body,
                content_type='application/x-www-form-urlencoded',
                HTTP_X_SLACK_REQUEST_TIMESTAMP=ts,
                HTTP_X_SLACK_SIGNATURE=sig,
            )

    def test_a_click_enqueues_the_reveal_with_the_run_the_node_and_the_thread(self):
        with patch('agentbuilder.tasks.process_slack_show_details.delay') as D:
            resp = self._click()
        self.assertEqual(resp.status_code, 200)
        D.assert_called_once_with(7, 'respondreply.details', 'https://hooks/1', 'C1', '9', 'T1')

    def test_a_value_this_build_never_wrote_is_refused_not_guessed(self):
        with patch('agentbuilder.tasks.process_slack_show_details.delay') as D:
            for bad in ('', 'nope', '7', '7|a.b'):
                self.assertEqual(self._click(bad).json().get('ignored'), 'bad details ref')
            D.assert_not_called()

    def test_it_never_reaches_the_settle_task(self):
        with (
            patch('agentbuilder.tasks.process_slack_interaction.delay') as S,
            patch('agentbuilder.tasks.process_slack_show_details.delay'),
        ):
            self._click()
        S.assert_not_called()


class SettleTaskTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        self.run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='gate',
            node_type='gate',
            status=NodeRun.Status.AWAITING_APPROVAL,
            outputs={'proposals': [{'summary': 'x'}]},
        )

    def test_approve_settles_with_index_zero(self):
        from ..tasks import process_slack_interaction

        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url') as resp,
        ):
            process_slack_interaction(self.run.id, True, 'https://slack/resp', 'bob')
        self.assertEqual(ap.call_args.kwargs['approved_indices'], [0])
        self.assertIn('Approved', resp.call_args[0][1]['text'])

    def test_reject_settles_empty(self):
        from ..tasks import process_slack_interaction

        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url') as resp,
        ):
            process_slack_interaction(self.run.id, False, 'https://slack/resp', 'bob')
        self.assertEqual(ap.call_args.kwargs['approved_indices'], [])
        self.assertIn('Rejected', resp.call_args[0][1]['text'])

    def test_wrong_tenant_refused(self):
        # a click from a different workspace can't settle this run
        from ..tasks import process_slack_interaction

        conn = Connection.objects.create(  # noqa: F841
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T-OWNER'},
        )
        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url') as resp,
        ):
            process_slack_interaction(
                self.run.id, True, 'https://slack/resp', 'bob', team_id='T-ATTACKER'
            )
        ap.assert_not_called()
        self.assertIn('another workspace', resp.call_args[0][1]['text'])

    def _slack_conn(self, approvers):
        Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'approvers': approvers},
        )

    def test_non_approver_cannot_approve(self):
        from ..tasks import process_slack_interaction

        self._slack_conn('U-BOSS')
        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url') as resp,
        ):
            process_slack_interaction(self.run.id, True, 'u', 'mallory', slack_user_id='U-MALLORY')
        ap.assert_not_called()
        self.assertIn('not on the approver list', resp.call_args[0][1]['text'])

    def test_listed_approver_can_approve(self):
        from ..tasks import process_slack_interaction

        self._slack_conn(['U-BOSS'])
        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url'),
        ):
            process_slack_interaction(self.run.id, True, 'u', 'boss', slack_user_id='U-BOSS')
        ap.assert_called_once()

    def test_non_approver_can_still_reject(self):
        from ..tasks import process_slack_interaction

        self._slack_conn('U-BOSS')
        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url'),
        ):
            process_slack_interaction(self.run.id, False, 'u', 'mallory', slack_user_id='U-MALLORY')
        ap.assert_called_once()  # reject is open; approved_indices=[]

    def test_already_settled_is_noop(self):
        from ..tasks import process_slack_interaction

        self.run.status = WorkflowRun.Status.DONE
        self.run.save()
        with (
            patch('agentbuilder.run_builder.approve_definition_gate') as ap,
            patch('agentbuilder.slack.post_to_response_url') as resp,
        ):
            process_slack_interaction(self.run.id, True, 'https://slack/resp', 'bob')
        ap.assert_not_called()
        self.assertIn('Already settled', resp.call_args[0][1]['text'])


class BuildingNotifyTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        conn = Connection.objects.create(
            workspace=self.project.workspace, owner=self.user, integration='slack', name='ws'
        )
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()
        self.run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='start',
            node_type='trigger',
            status=NodeRun.Status.DONE,
            outputs={'via': 'slack', 'channel': 'C1', 'thread_ts': '9'},
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='fix',
            node_type='launch_run',
            status=NodeRun.Status.AWAITING_APPROVAL,
            outputs={},
        )

    def test_posts_building_now_when_coding_starts(self):
        from ..tasks import _maybe_notify_slack_building

        with patch('agentbuilder.slack.SlackClient') as C:
            _maybe_notify_slack_building(self.run)
        C.return_value.post_message.assert_called_once()
        self.assertIn('writing the code', C.return_value.post_message.call_args[0][1])

    def test_noop_when_still_parked_on_a_gate(self):
        from ..tasks import _maybe_notify_slack_building

        NodeRun.objects.filter(run=self.run, node_id='fix').update(node_type='gate')
        with patch('agentbuilder.slack.SlackClient') as C:
            _maybe_notify_slack_building(self.run)
        C.return_value.post_message.assert_not_called()


class ApprovalPostHookTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = Project.objects.create(
            workspace=workspace_for(self.user), name='p', owner=self.user
        )
        conn = Connection.objects.create(
            workspace=self.project.workspace, owner=self.user, integration='slack', name='ws'
        )
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()
        self.run = WorkflowRun.objects.create(
            owner=self.user,
            project=self.project,
            spec={'nodes': [], 'edges': []},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='start',
            node_type='trigger',
            status=NodeRun.Status.DONE,
            outputs={'via': 'slack', 'channel': 'C1', 'thread_ts': '9'},
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='summarize',
            node_type='agent',
            status=NodeRun.Status.DONE,
            outputs={'output': 'Add a health check'},
        )
        NodeRun.objects.create(
            run=self.run,
            node_id='gate',
            node_type='gate',
            status=NodeRun.Status.AWAITING_APPROVAL,
            outputs={'proposals': [{'summary': 's'}]},
        )

    def test_posts_buttons_for_slack_run(self):
        from ..tasks import _maybe_post_slack_approval

        with patch('agentbuilder.slack.SlackClient') as C:
            _maybe_post_slack_approval(self.run)
        C.return_value.post_message.assert_called_once()
        kwargs = C.return_value.post_message.call_args.kwargs
        blocks = kwargs['blocks']
        self.assertEqual(kwargs['thread_ts'], '9')
        self.assertIn('Add a health check', json.dumps(blocks))
        self.assertIn('slack_gate_approve', json.dumps(blocks))

    def test_noop_for_non_slack_run(self):
        from ..tasks import _maybe_post_slack_approval

        NodeRun.objects.filter(run=self.run, node_id='start').update(outputs={'via': 'github'})
        with patch('agentbuilder.slack.SlackClient') as C:
            _maybe_post_slack_approval(self.run)
        C.return_value.post_message.assert_not_called()
