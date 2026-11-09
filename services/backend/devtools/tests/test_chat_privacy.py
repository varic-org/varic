"""R560: a chat belongs to the workspace, is private to its author until shared, and a shared
chat is read and copied by other members -- never continued. A chat may have no project
(the workspace AI Chat); one with a project is shown in that project alone.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_privacy
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase, tag

from ..factories import mkproject, workspace_for
from ..models import (
    DevToolsAttachment,
    DevToolsConversation,
    DevToolsMessage,
    DevToolsPlan,
    WorkspaceMembership,
)

API = '/api/devtools'


class _Round:
    def __init__(self, text):
        self.text_stream, self.stop_reason, self.usage = [text], 'end_turn', None
        self.content = [SimpleNamespace(type='text', text=text)]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self


def _stub_client(seen):
    def stream(**kw):
        seen.append(kw)
        return _Round('Stub answer.')

    return SimpleNamespace(messages=SimpleNamespace(stream=stream, create=stream))


class _Two(TestCase):
    """Ann owns the workspace and a project in it; Bob is another active member."""

    def setUp(self):
        self.ann = User.objects.create_user('ann', 'ann@t.com', 'pw')
        self.bob = User.objects.create_user('bob', 'bob@t.com', 'pw')
        self.ws = workspace_for(self.ann)
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.bob,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.project = mkproject(name='P', owner=self.ann, execution_mode='cloud')
        self.a = Client()
        self.a.force_login(self.ann)
        self.b = Client()
        self.b.force_login(self.bob)

    def _chat(self, owner, project=None, **kw):
        conv = DevToolsConversation.objects.create(
            owner=owner, workspace=self.ws, project=project, title='t', **kw
        )
        DevToolsMessage.objects.create(conversation=conv, role='user', content='hello')
        DevToolsMessage.objects.create(conversation=conv, role='assistant', content='hi there')
        return conv

    def _ids(self, client, url):
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200, resp.content)
        return {row['id'] for row in resp.json()}

    def _project_list(self, client):
        return self._ids(client, f'{API}/conversations/?project_id={self.project.id}')

    def _ws_list(self, client):
        return self._ids(client, f'{API}/workspaces/{self.ws.id}/conversations/')

    def _ws(self, client, method, conv, tail='', body=None):
        url = f'{API}/workspaces/{self.ws.id}/conversations/{conv.id}/{tail}'
        if method == 'get':
            return client.get(url)
        return getattr(client, method)(
            url, data=json.dumps(body or {}), content_type='application/json'
        )


@tag('desktop')
class PrivateUntilSharedTests(_Two):
    def test_the_author_sees_a_private_chat_and_another_member_does_not(self):
        conv = self._chat(self.ann, self.project)
        self.assertIn(str(conv.id), self._project_list(self.a))
        self.assertNotIn(str(conv.id), self._project_list(self.b))
        resp = self.b.get(f'{API}/conversations/{conv.id}/messages/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(self._ws(self.b, 'get', conv, 'messages/').status_code, 404)

    def test_a_projectless_private_chat_is_hidden_from_another_member(self):
        conv = self._chat(self.ann)
        self.assertIn(str(conv.id), self._ws_list(self.a))
        self.assertNotIn(str(conv.id), self._ws_list(self.b))
        self.assertEqual(self._ws(self.a, 'get', conv, 'messages/').status_code, 200)
        self.assertEqual(self._ws(self.b, 'get', conv, 'messages/').status_code, 404)

    def test_only_the_author_shares(self):
        conv = self._chat(self.ann)
        self.assertEqual(self._ws(self.b, 'post', conv, 'share/').status_code, 404)
        resp = self._ws(self.a, 'post', conv, 'share/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['visibility'], 'shared')
        self.assertEqual(self._ws(self.b, 'post', conv, 'unshare/').status_code, 403)
        self.assertEqual(self._ws(self.a, 'post', conv, 'unshare/').json()['visibility'], 'private')
        self.assertNotIn(str(conv.id), self._ws_list(self.b))

    def test_a_shared_chat_is_read_by_a_member_who_cannot_post_to_it(self):
        conv = self._chat(self.ann, self.project, visibility='shared')
        rows = self.b.get(f'{API}/conversations/?project_id={self.project.id}').json()
        row = next(r for r in rows if r['id'] == str(conv.id))
        self.assertEqual((row['mine'], row['visibility'], row['author']), (False, 'shared', 'ann'))
        resp = self.b.get(f'{API}/conversations/{conv.id}/messages/?project_id={self.project.id}')
        self.assertEqual([m['content'] for m in resp.json()['messages']], ['hello', 'hi there'])
        send = self.b.post(
            f'{API}/chat/stream/?project_id={self.project.id}',
            data=json.dumps({'message': 'me too', 'conversation_id': str(conv.id)}),
            content_type='application/json',
        )
        self.assertEqual(send.status_code, 403, send.content)
        for method, tail in (('patch', ''), ('patch', 'toggle-pin/'), ('delete', '')):
            resp = getattr(self.b, method)(
                f'{API}/conversations/{conv.id}/{tail}?project_id={self.project.id}',
                data=json.dumps({'title': 'mine now'}),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 403, (method, tail, resp.content))
        self.assertEqual(conv.messages.count(), 2)

    def test_copy_makes_a_private_chat_for_the_copier_with_the_messages(self):
        conv = self._chat(self.ann, self.project, visibility='shared')
        resp = self._ws(self.b, 'post', conv, 'copy/')
        self.assertEqual(resp.status_code, 200, resp.content)
        copy = DevToolsConversation.objects.get(id=resp.json()['id'])
        self.assertEqual((copy.owner, copy.visibility), (self.bob, 'private'))
        self.assertEqual((copy.project, copy.workspace), (self.project, self.ws))
        self.assertEqual(
            list(copy.messages.order_by('timestamp').values_list('content', flat=True)),
            ['hello', 'hi there'],
        )
        self.assertIn(str(copy.id), self._project_list(self.b))
        self.assertNotIn(str(copy.id), self._project_list(self.a))

    def test_a_private_chat_cannot_be_copied_by_another_member(self):
        conv = self._chat(self.ann)
        self.assertEqual(self._ws(self.b, 'post', conv, 'copy/').status_code, 404)

    def test_a_stranger_reaches_nothing(self):
        conv = self._chat(self.ann, visibility='shared')
        eve = User.objects.create_user('eve', 'e@t.com', 'pw')
        c = Client()
        c.force_login(eve)
        self.assertIn(self._ws(c, 'get', conv, 'messages/').status_code, (403, 404))
        self.assertIn(
            c.get(f'{API}/workspaces/{self.ws.id}/conversations/').status_code, (403, 404)
        )


@tag('desktop')
class ProjectOrWorkspaceTests(_Two):
    def test_a_project_chat_is_listed_in_its_project_only(self):
        mine = self._chat(self.ann, self.project)
        loose = self._chat(self.ann)
        other = mkproject(name='Q', owner=self.ann, execution_mode='cloud')
        self.assertEqual(self._project_list(self.a), {str(mine.id)})
        self.assertEqual(self._ws_list(self.a), {str(loose.id)})
        self.assertEqual(self._ids(self.a, f'{API}/conversations/?project_id={other.id}'), set())

    def test_a_projectless_chat_streams_on_the_workspace_key(self):
        from .. import workspace_keys

        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            workspace_keys.save(self.ann, self.ws, 'anthropic', 'sk-ant-ws')
        seen, keys = [], []

        def client_for(key):
            keys.append(key)
            return _stub_client(seen)

        with patch('llm_core.vendor_http.anthropic_client', side_effect=client_for):
            resp = self.a.post(
                f'{API}/workspaces/{self.ws.id}/chat/stream/',
                data=json.dumps({'message': 'what is a monad?', 'model': 'claude-haiku-4-5'}),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 200, b'' if resp.streaming else resp.content)
            body = b''.join(resp.streaming_content).decode()
        self.assertIn('Stub answer.', body)
        self.assertEqual(keys, ['sk-ant-ws'])
        conv = DevToolsConversation.objects.get()
        self.assertEqual((conv.project, conv.workspace, conv.owner), (None, self.ws, self.ann))
        self.assertEqual(conv.visibility, 'private')
        self.assertEqual(self._ws_list(self.a), {str(conv.id)})
        self.assertEqual(self._project_list(self.a), set())
        self.assertNotIn('read_file', json.dumps([t['name'] for t in seen[0]['tools']]))

    def test_a_projectless_chat_without_any_key_is_refused_by_name(self):
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': ''}):
            resp = self.a.post(
                f'{API}/workspaces/{self.ws.id}/chat/stream/',
                data=json.dumps({'message': 'hi', 'model': 'claude-haiku-4-5'}),
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 400)
        self.assertIn('workspace', resp.json()['detail'])
        self.assertFalse(DevToolsConversation.objects.exists())


@tag('desktop')
class TheLeakSitesRespectPrivacyTests(_Two):
    def test_an_attachment_of_a_private_chat_is_not_served_to_another_member(self):
        conv = self._chat(self.ann, self.project)
        att = DevToolsAttachment.objects.create(
            project=self.project,
            conversation=conv,
            message=conv.messages.first(),
            name='a.txt',
            data=b'secret',
            size=6,
        )
        url = f'{API}/attachments/{att.id}/?project_id={self.project.id}'
        self.assertEqual(self.a.get(url).status_code, 200)
        self.assertEqual(self.b.get(url).status_code, 404)
        conv.visibility = 'shared'
        conv.save()
        self.assertEqual(self.b.get(url).status_code, 200)

    def test_a_plan_of_a_private_chat_is_hidden_from_another_member(self):
        conv = self._chat(self.ann, self.project)
        msg = conv.messages.get(role='assistant')
        DevToolsPlan.objects.create(
            project=self.project, conversation=conv, message_id=str(msg.id), title='p', content='c'
        )
        url = f'{API}/plans/{msg.id}/?project_id={self.project.id}'
        self.assertEqual(self.a.get(url).status_code, 200)
        self.assertEqual(self.b.get(url).status_code, 404)
        put = self.b.put(
            url,
            data=json.dumps({'content': 'x', 'base_revision': 1}),
            content_type='application/json',
        )
        self.assertEqual(put.status_code, 404)

    def test_a_ticket_never_inherits_the_stream_of_someone_elses_private_chat(self):
        from ..models import RunSession

        stream = RunSession.objects.create(owner=self.ann, project=self.project, name='s')
        conv = self._chat(self.ann, self.project, stream=stream)
        from .. import conversation_access

        for user, expected in ((self.bob, None), (self.ann, conv)):
            self.assertEqual(
                conversation_access.source_conversation(self.project, str(conv.id), user),
                expected,
            )
        self.assertIsNone(conversation_access.source_conversation(self.project, 'nope', self.ann))
