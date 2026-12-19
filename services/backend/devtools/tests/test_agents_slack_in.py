"""DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_slack_in"""

import base64
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from devtools import agents_slack_in, agents_socket
from devtools.models import AgentEvent, AgentTurn
from devtools.tests.test_cloud_agents_slack import SlackCase

MSG = {'type': 'message', 'channel': 'C9', 'ts': '1.0', 'user': 'U1', 'text': 'hi'}


def edit(old, new, **kw):
    return {'type': 'message', 'subtype': 'message_changed', 'channel': 'C9', 'event_ts': '5.0',
            'message': {'user': 'U1', 'ts': '1.0', 'text': new, **kw},
            'previous_message': {'text': old}}  # fmt: skip


class InboundTests(SimpleTestCase):
    def test_a_message_a_mention_and_a_direct_message(self):
        kind, body, key = agents_slack_in.inbound(MSG, 'T1')
        self.assertEqual(key, 'message:T1:C9:1.0:')
        self.assertEqual((kind, body['dm'], body['thread_ts'], body['text']),
                         ('message', False, '1.0', 'hi'))  # fmt: skip
        self.assertEqual(
            agents_slack_in.inbound({**MSG, 'type': 'app_mention'}, 'T1')[0], 'mention'
        )
        kind, body, _ = agents_slack_in.inbound({**MSG, 'channel_type': 'im'}, 'T1')
        self.assertEqual((kind, body['dm']), ('mention', True))

    def test_a_broadcast_and_a_shared_file_are_kept_and_joins_are_not(self):
        for sub in ('thread_broadcast', 'file_share'):
            self.assertTrue(agents_slack_in.inbound({**MSG, 'subtype': sub}, 'T1'), sub)
        self.assertIsNone(agents_slack_in.inbound({**MSG, 'subtype': 'channel_join'}, 'T1'))

    def test_another_app_s_post_has_one_key_and_no_person(self):
        post = {**MSG, 'bot_id': 'B1', 'app_id': 'A1'}
        kind, body, key = agents_slack_in.inbound(post, 'T1', 'AVARIC')
        self.assertEqual((kind, body['user'], body['app']['user'], key),
                         ('message', None, 'U1', 'app:T1:C9:1.0:'))  # fmt: skip
        named = agents_slack_in.inbound({**post, 'type': 'app_mention'}, 'T1', 'AVARIC')
        self.assertEqual(named[2], key)
        self.assertIsNone(agents_slack_in.inbound(post, 'T1', 'A1'))

    def test_an_edit_by_a_person_is_a_message_with_the_old_text_and_the_original_ts(self):
        got = agents_slack_in.inbound(edit('hi', 'hi there', files=[{'url_private': 'u'}]), 'T1')
        kind, body, _ = got
        self.assertEqual((kind, body['text'], body['edited_from'], body['ts'], body['files']),
                         ('message', 'hi there', 'hi', '1.0', []))  # fmt: skip
        self.assertEqual((body['channel'], body['user'], body['dm']), ('C9', 'U1', False))
        dm = agents_slack_in.inbound({**edit('a', 'b'), 'channel_type': 'im'}, 'T1')
        self.assertEqual(dm[0], 'message')

    def test_an_unfurl_and_a_bot_s_edit_are_dropped(self):
        self.assertIsNone(agents_slack_in.inbound(edit('hi', 'hi'), 'T1'))
        self.assertIsNone(agents_slack_in.inbound(edit('hi', 'ho', bot_id='B1'), 'T1'))

    def test_the_edit_of_a_deleted_parent_is_dropped_but_an_edited_file_message_is_not(self):
        gone = edit('hi', 'This message was deleted.', subtype='tombstone', user='USLACKBOT')
        self.assertIsNone(agents_slack_in.inbound(gone, 'T1'))
        shared = edit('hi', 'hi there', subtype='file_share')
        self.assertEqual(agents_slack_in.inbound(shared, 'T1')[0], 'message')

    def test_files_are_trimmed_to_what_is_needed_and_to_five(self):
        files = [{'name': f'{i}.txt', 'mimetype': 'text/plain', 'size': 3, 'url_private': f'u{i}',
                  'thumb_64': 'x', 'id': 'F'} for i in range(7)] + [{'name': 'no-url'}]  # fmt: skip
        got = agents_slack_in.inbound({**MSG, 'subtype': 'file_share', 'files': files}, 'T1')[1]
        self.assertEqual(len(got['files']), 5)
        self.assertEqual(got['files'][0],
                         {'id': 'F', 'name': '0.txt', 'mimetype': 'text/plain', 'size': 3, 'url_private': 'u0'})  # fmt: skip


class FilesTests(SlackCase):
    def started(self, files):
        self.trigger('mention')
        self.mention()
        turn = AgentTurn.objects.get()
        said = AgentEvent.objects.get(turn=turn)
        AgentEvent.objects.filter(pk=said.pk).update(payload={**said.payload, 'files': files})
        return turn

    def test_files_come_as_base64_and_a_failure_is_named_with_why(self):
        self.slack.download.side_effect = [b'hello', ValueError('too large'), OSError('403')]
        got = agents_slack_in.files(self.started([{'name': n, 'url_private': 'u'} for n in 'abc']))
        self.assertEqual(got, [{'name': 'a', 'data': base64.b64encode(b'hello').decode()},
                               {'name': 'b', 'error': 'too large'},
                               {'name': 'c', 'error': 'not given'}])  # fmt: skip

    def test_a_turn_without_files_fetches_nothing(self):
        self.assertEqual(agents_slack_in.files(self.started([])), [])
        self.slack.download.assert_not_called()


class SocketTests(SlackCase):
    def send(self, *events):
        sdk = {n: mock.Mock()
               for n in ('slack_sdk', 'slack_sdk.socket_mode', 'slack_sdk.socket_mode.response')}  # fmt: skip
        with mock.patch.dict('sys.modules', sdk):
            for event in events:
                req = SimpleNamespace(type='events_api', envelope_id='e', payload={'event': event})
                agents_socket._on_request('T1', mock.Mock(), req)
        return list(AgentEvent.objects.order_by('id'))

    def test_a_direct_message_is_a_mention(self):
        [e] = self.send({**MSG, 'channel': 'D1', 'channel_type': 'im'})
        self.assertEqual(
            (e.status, e.payload['kind'], e.payload['dm']), ('received', 'mention', True)
        )

    def test_an_edit_is_not_a_repeat_of_its_message_but_a_resent_edit_is(self):
        event = edit('hi', 'hi there')
        sent = self.send(MSG, event, {**event, 'event_ts': '6.0'}, edit('hi there', 'hi again'))
        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[1].payload['edited_from'], 'hi')
