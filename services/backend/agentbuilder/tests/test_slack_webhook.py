"""Slack adapter, the INBOUND edge: the signing-secret contract and everything the
webhook drops before a workflow is ever reached — a stale or tampered signature, a
Slack retry, a bot's own message, a non-mention event, a duplicate delivery — plus the
uninstall that MARKS the connection dead without destroying it, and the one mention
that does enqueue.

Hermetic: no real Slack. `verify_signature` is pure; the webhook uses the Django test
client with a hand-computed signature and a patched dedup + task."""

import hashlib
import hmac
import json
import time
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase, override_settings, tag

from credentials_core import EXPIRED, record_state
from devtools.models import Project

from ..models import Connection
from ..slack import verify_signature

SECRET = 'shhh-signing-secret'
BASE = '/api/agent/workflow'


def _sign(body: bytes, secret=SECRET, ts=None):
    ts = ts or str(int(time.time()))
    base = b'v0:' + ts.encode() + b':' + body
    sig = 'v0=' + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return ts, sig


class SignatureTests(SimpleTestCase):
    def test_valid(self):
        body = b'{"a":1}'
        ts, sig = _sign(body)
        self.assertTrue(verify_signature(body, ts, sig, SECRET))

    def test_tampered_body_fails(self):
        ts, sig = _sign(b'{"a":1}')
        self.assertFalse(verify_signature(b'{"a":2}', ts, sig, SECRET))

    def test_stale_timestamp_fails(self):
        body = b'{"a":1}'
        old = str(int(time.time()) - 60 * 10)
        ts, sig = _sign(body, ts=old)
        self.assertFalse(verify_signature(body, ts, sig, SECRET))

    def test_missing_pieces_fail_closed(self):
        self.assertFalse(verify_signature(b'{}', '', '', SECRET))
        self.assertFalse(verify_signature(b'{}', str(int(time.time())), 'v0=x', ''))


class WebhookTests(TestCase):
    def setUp(self):
        self.client = Client()

    def _post(self, payload, headers=None, sign=True):
        body = json.dumps(payload).encode()
        h = {}
        if sign:
            ts, sig = _sign(body)
            h = {'HTTP_X_SLACK_REQUEST_TIMESTAMP': ts, 'HTTP_X_SLACK_SIGNATURE': sig}
        h.update(headers or {})
        return self.client.post(
            f'{BASE}/webhook/slack/', data=body, content_type='application/json', **h
        )

    def test_missing_secret_is_503(self):
        with patch.dict('os.environ', {}, clear=False):
            import os

            os.environ.pop('VARIC_SLACK_SIGNING_SECRET', None)
            resp = self.client.post(
                f'{BASE}/webhook/slack/', data=b'{}', content_type='application/json'
            )
        self.assertEqual(resp.status_code, 503)

    def test_bad_signature_is_401(self):
        with patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}):
            resp = self.client.post(
                f'{BASE}/webhook/slack/',
                data=b'{"x":1}',
                content_type='application/json',
                HTTP_X_SLACK_REQUEST_TIMESTAMP=str(int(time.time())),
                HTTP_X_SLACK_SIGNATURE='v0=deadbeef',
            )
        self.assertEqual(resp.status_code, 401)

    def test_url_verification_challenge(self):
        with patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}):
            resp = self._post({'type': 'url_verification', 'challenge': 'abc123'})
        self.assertEqual(resp.json().get('challenge'), 'abc123')

    def test_retry_is_ignored(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.tasks.process_slack_mention') as task,
        ):
            resp = self._post(
                {'event': {'type': 'app_mention', 'ts': '1'}},
                headers={'HTTP_X_SLACK_RETRY_NUM': '1'},
            )
        self.assertEqual(resp.json().get('ignored'), 'retry')
        task.delay.assert_not_called()

    def test_bot_message_ignored(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.tasks.process_slack_mention') as task,
        ):
            resp = self._post({'event': {'type': 'app_mention', 'bot_id': 'B1', 'ts': '1'}})
        self.assertEqual(resp.json().get('ignored'), 'bot message')
        task.delay.assert_not_called()

    def test_non_app_mention_ignored(self):
        # The workflow answers mentions only; a plain message goes to cloud agents' `match`
        # triggers (devtools/agents_slack.py), and anything else is ignored outright.
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('agentbuilder.tasks.process_slack_mention') as task,
            patch('devtools.tasks.agent_slack_message') as agents_task,
            patch('core.background.submit') as submit,
        ):
            self._post({'event': {'type': 'message', 'ts': '1', 'channel': 'C1', 'text': 'hi'}})
            resp = self._post({'event': {'type': 'reaction_added', 'ts': '2'}})
        self.assertIn('ignored', resp.json())
        task.delay.assert_not_called()
        self.assertIs(submit.call_args.args[0], agents_task)
        self.assertEqual(submit.call_args.args[1]['text'], 'hi')

    def test_duplicate_dropped(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=True),
            patch('agentbuilder.tasks.process_slack_mention') as task,
        ):
            resp = self._post(
                {'event_id': 'Ev1', 'event': {'type': 'app_mention', 'channel': 'C1', 'ts': '1'}}
            )
        self.assertEqual(resp.json().get('ignored'), 'duplicate')
        task.delay.assert_not_called()

    def _slack_conn(self, team='T1', name='ws', **public):
        from django.contrib.auth import get_user_model

        u = get_user_model().objects.create_user(username=f'u-{name}', password='pw')
        project = Project.objects.create(name=f'p-{name}', owner=u)
        return Connection.objects.create(
            workspace=project.workspace,
            owner=u,
            integration='slack',
            name=name,
            public_config={'team_id': team, **public},
        )

    def _revoke(self, kind='app_uninstalled', team='T1'):
        with patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}):
            return self._post({'team_id': team, 'event': {'type': kind}})

    def test_uninstall_marks_the_grant_expired_and_keeps_every_setting(self):
        """THE BUG, hit on uat. Re-installing the app to grant new scopes used to
        DELETE the row, so the allowlist went with it and the fresh row
        denied every channel — a mention dropped one step after being matched."""
        conn = self._slack_conn(channels=['C1'], approvers='U9')
        resp = self._revoke()
        self.assertEqual(resp.json(), {'ok': True})
        conn.refresh_from_db()
        self.assertEqual(record_state(conn.public_config, can_check=False), EXPIRED)
        self.assertEqual(conn.public_config['channels'], ['C1'])
        self.assertEqual(conn.public_config['approvers'], 'U9')
        self.assertEqual(conn.public_config['team_id'], 'T1')

    def test_tokens_revoked_marks_it_too(self):
        conn = self._slack_conn(channels=['C1'])
        self._revoke('tokens_revoked')
        conn.refresh_from_db()
        self.assertEqual(record_state(conn.public_config, can_check=False), EXPIRED)

    def test_a_second_revoke_changes_nothing(self):
        conn = self._slack_conn(channels=['C1'])
        self._revoke()
        conn.refresh_from_db()
        first = dict(conn.public_config)
        self._revoke('tokens_revoked')
        conn.refresh_from_db()
        self.assertEqual(record_state(conn.public_config, can_check=False), EXPIRED)
        self.assertEqual(conn.public_config['channels'], first['channels'])
        self.assertEqual(Connection.objects.filter(integration='slack').count(), 1)

    def test_another_workspace_is_untouched(self):
        mine = self._slack_conn(team='T1', name='mine', channels=['C1'])
        theirs = self._slack_conn(team='T2', name='theirs', channels=['C2'])
        self._revoke(team='T1')
        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual(record_state(mine.public_config, can_check=False), EXPIRED)
        self.assertNotEqual(record_state(theirs.public_config, can_check=False), EXPIRED)

    def test_valid_mention_enqueues(self):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('devtools.tasks.agent_slack_mention') as task,
            patch('core.background.submit') as submit,
        ):
            resp = self._post(
                {
                    'event_id': 'Ev2',
                    'team_id': 'T1',
                    'event': {
                        'type': 'app_mention',
                        'channel': 'C1',
                        'ts': '9',
                        'user': 'U1',
                        'text': '@varic fix it',
                    },
                }
            )
        self.assertEqual(resp.json(), {'ok': True})
        submit.assert_called_once()
        self.assertIs(submit.call_args.args[0], task)
        arg = submit.call_args.args[1]
        self.assertEqual(arg['channel'], 'C1')
        self.assertEqual(arg['thread_ts'], '9')  # falls back to ts when no thread_ts
        self.assertTrue(arg['workflow_otherwise'])  # no agent takes it: the workflow does

    def _event(self, event):
        with (
            patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
            patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False),
            patch('core.background.submit') as submit,
        ):
            self._post({'event_id': 'Ev3', 'team_id': 'T1', 'event': event})
        return submit

    def test_a_direct_message_enqueues_a_mention_and_a_bot_or_a_join_is_ignored(self):
        from devtools.tasks import agent_slack_mention

        dm = {
            'type': 'message',
            'channel_type': 'im',
            'channel': 'D1',
            'ts': '9',
            'user': 'U1',
            'text': 'hi',
        }
        submit = self._event(dm)
        self.assertIs(submit.call_args.args[0], agent_slack_mention)
        self.assertTrue(submit.call_args.args[1]['dm'])
        for drop in ({'bot_id': 'B1'}, {'subtype': 'channel_join'}):
            self._event({**dm, **drop}).assert_not_called()

    def test_an_edit_s_dedup_key_has_its_event_ts_so_it_is_not_the_original_message(self):
        msg = {'type': 'message', 'channel': 'C1', 'ts': '9', 'user': 'U1', 'text': 'hi'}
        edit = {'type': 'message', 'subtype': 'message_changed', 'channel': 'C1', 'event_ts': '12',
                'message': {'user': 'U1', 'ts': '9', 'text': 'hi there'},
                'previous_message': {'text': 'hi'}}  # fmt: skip
        keys = []
        for event in (msg, edit, {**msg, 'channel_type': 'im'}):
            with (
                patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}),
                patch('agentbuilder.api_workflow._slack_dedup_seen', return_value=False) as seen,
                patch('core.background.submit'),
            ):
                self._post({'event_id': 'Ev4', 'team_id': 'T1', 'event': event})
            keys.append(seen.call_args.args[1])
        self.assertEqual(keys, ['msg:C1:9:', 'msg:C1:9:12', 'dm:C1:9:'])

    def test_the_mention_carries_the_files_of_its_message(self):
        file = {
            'name': 'a.txt',
            'mimetype': 'text/plain',
            'size': 1,
            'url_private': 'u',
            'id': 'F1',
        }
        event = {
            'type': 'app_mention',
            'channel': 'C1',
            'ts': '9',
            'user': 'U1',
            'text': 'see',
            'files': [file],
        }
        self.assertEqual(self._event(event).call_args.args[1]['files'],
                         [{k: v for k, v in file.items() if k != 'id'}])  # fmt: skip


class DedupLatchTests(SimpleTestCase):
    """ONE latch, TWO opposite failure directions — which is the whole reason `on_error`
    is a parameter rather than a constant.

    The mention dedup must FAIL OPEN: a redis outage that dropped mentions would cost a
    run the user asked for. The deny notice must FAIL CLOSED: an outage that made the
    latch untakeable had varic repeat "I'm not set up to answer here" on every single
    mention, in the channel it had just been told to stay out of.
    """

    def test_an_outage_lets_a_mention_through(self):
        from ..api_workflow import _slack_dedup_seen

        with patch('redis.Redis.from_url', side_effect=OSError('redis is down')):
            self.assertFalse(_slack_dedup_seen('k'))

    def test_an_outage_reads_as_ALREADY_LATCHED_for_a_caller_that_asks(self):
        from ..api_workflow import _slack_dedup_seen

        with patch('redis.Redis.from_url', side_effect=OSError('redis is down')):
            self.assertTrue(_slack_dedup_seen('k', on_error=True))

    def test_releasing_a_latch_never_raises(self):
        from ..api_workflow import _slack_dedup_clear

        with patch('redis.Redis.from_url', side_effect=OSError('redis is down')):
            _slack_dedup_clear('k')  # best-effort: a release nobody can make is not an error


@tag('desktop')
@override_settings(BACKGROUND_BACKEND='threads')
class DesktopLatchTests(SimpleTestCase):
    """The desktop profile has no redis: the same latch, held in the one worker process.
    Before it existed every call raised on the missing broker setting and fell to
    `on_error` — nothing was ever deduplicated, and the deny notice was never sent."""

    def setUp(self):
        from .. import api_workflow_slack

        patcher = patch.dict(api_workflow_slack._local_latch, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_first_sight_is_unseen_and_the_second_is_seen_with_no_redis(self):
        from ..api_workflow import _slack_dedup_seen

        with patch('redis.Redis.from_url', side_effect=AssertionError('no redis on desktop')):
            self.assertFalse(_slack_dedup_seen('Ev1', 'C1:1.0', on_error=True))
            self.assertTrue(_slack_dedup_seen('Ev2', 'C1:1.0'))  # ANY key seen
            self.assertTrue(_slack_dedup_seen('Ev2'))  # and the unseen one was marked
            self.assertFalse(_slack_dedup_seen(None, ''))  # empty keys are not keys

    def test_a_latch_expires_after_its_ttl_and_a_cleared_one_is_free_at_once(self):
        from ..api_workflow import _slack_dedup_clear, _slack_dedup_seen

        with patch('agentbuilder.api_workflow_slack.time.monotonic') as clock:
            clock.return_value = 1000.0
            self.assertFalse(_slack_dedup_seen('k', 'j', ttl=60))
            clock.return_value = 1059.0
            self.assertTrue(_slack_dedup_seen('k', ttl=60))
            clock.return_value = 1060.0
            self.assertFalse(_slack_dedup_seen('k', ttl=60))
            _slack_dedup_clear('j', 'never-taken')
            self.assertFalse(_slack_dedup_seen('j', ttl=60))
