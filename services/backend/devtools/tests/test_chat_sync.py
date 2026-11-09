"""The desktop's landing chats run on this computer and their text syncs to the hosted
workspace, private to the author (Addendum W).

Hosted: `POST /workspaces/{id}/conversations/sync/` creates or finds the author's chat by its
client id and appends messages by theirs, so a retry is a no-op. It cannot set visibility, and
an attachment is its name.

Desktop: `unsynced/` lists what has not reached hosted, `{id}/synced/` records that it did,
and `import/` brings a hosted chat here. A project's chats never sync.

    infra/scripts/backend_tests.sh devtools.tests.test_chat_sync          # hosted half
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_sync   # desktop half
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest import skipIf, skipUnless

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, tag

from .. import team_link
from ..factories import mkproject, workspace_for
from ..models import DevToolsAttachment, DevToolsConversation, DevToolsMessage
from ..models import WorkspaceMembership as M

DESKTOP = bool(getattr(settings, 'VARIC_HOST_TOKEN', ''))
T0 = datetime(2026, 10, 19, 9, 0, tzinfo=UTC)


def message(text='hi', role='user', minutes=0, **more):
    return {
        'client_id': str(uuid.uuid4()),
        'role': role,
        'content': text,
        'model': 'gpt-5.6-luna' if role == 'assistant' else '',
        'created_at': (T0 + timedelta(minutes=minutes)).isoformat(),
        **more,
    }


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)

    def post(self, path, body, client=None):
        return (client or self.client).post(
            f'/api/devtools/workspaces/{self.ws.id}/conversations/{path}',
            json.dumps(body),
            content_type='application/json',
        )


@skipIf(DESKTOP, 'hosted profile only')
class OnHosted(_Base):
    def sync(self, body, client=None):
        return self.post('sync/', body, client)

    def test_a_sync_creates_the_authors_private_chat(self):
        body = {
            'client_id': str(uuid.uuid4()),
            'title': 'Monads',
            'messages': [message(), message('yo', 'assistant', 1)],
        }
        res = self.sync(body)
        self.assertEqual(res.status_code, 200, res.content)
        conv = DevToolsConversation.objects.get(pk=res.json()['id'])
        self.assertEqual(
            (conv.owner, conv.workspace, conv.project, conv.visibility),
            (self.user, self.ws, None, 'private'),
        )
        self.assertEqual(res.json()['synced'], [m['client_id'] for m in body['messages']])
        self.assertEqual(
            list(conv.messages.values_list('content', 'model_used')),
            [('hi', None), ('yo', 'gpt-5.6-luna')],
        )
        self.assertEqual(conv.messages.first().timestamp, T0)

    def test_a_retry_is_a_no_op_and_new_messages_append(self):
        body = {'client_id': str(uuid.uuid4()), 'messages': [message()]}
        first = self.sync(body).json()
        again = self.sync(body).json()
        self.assertEqual(first['id'], again['id'])
        self.assertEqual(DevToolsMessage.objects.count(), 1)
        body['messages'].append(message('more', minutes=2))
        self.sync(body)
        self.assertEqual(DevToolsMessage.objects.count(), 2)

    def test_a_hosted_chat_continued_on_the_desktop_syncs_into_itself(self):
        conv = DevToolsConversation.objects.create(owner=self.user, workspace=self.ws, title='web')
        res = self.sync({'client_id': str(conv.id), 'messages': [message()]})
        self.assertEqual(res.json()['id'], str(conv.id))
        self.assertEqual(DevToolsConversation.objects.count(), 1)

    def test_another_members_chat_is_404_and_never_attached_to(self):
        other = User.objects.create_user('them', 'them@example.com', 'pw')
        M.objects.create(workspace=self.ws, user=other, role=M.Role.MEMBER, status=M.Status.ACTIVE)
        theirs = DevToolsConversation.objects.create(
            owner=other, workspace=self.ws, client_id=uuid.uuid4(), visibility='shared'
        )
        for cid in (theirs.client_id, theirs.id):
            with self.subTest(cid=cid):
                res = self.sync({'client_id': str(cid), 'messages': [message()]})
                self.assertEqual(res.status_code, 404)
        self.assertEqual(theirs.messages.count(), 0)
        self.assertEqual(DevToolsConversation.objects.count(), 1)

    def test_a_sync_cannot_set_visibility_or_carry_bytes_or_a_project(self):
        cid = str(uuid.uuid4())
        for body in (
            {'client_id': cid, 'visibility': 'shared'},
            {'client_id': cid, 'project_id': 1},
            {
                'client_id': cid,
                'messages': [message(attachments=[{'name': 'a.png', 'data': 'AAAA'}])],
            },
        ):
            with self.subTest(body=list(body)):
                self.assertEqual(self.sync(body).status_code, 422)
        self.assertFalse(DevToolsConversation.objects.exists())
        shared = self.sync({'client_id': cid}).json()['id']
        DevToolsConversation.objects.filter(pk=shared).update(visibility='shared')
        self.sync({'client_id': cid, 'title': 'renamed'})
        self.assertEqual(DevToolsConversation.objects.get(pk=shared).visibility, 'shared')

    def test_an_attachment_is_its_name(self):
        res = self.sync(
            {
                'client_id': str(uuid.uuid4()),
                'messages': [message(attachments=[{'name': 'q3.pdf'}])],
            }
        )
        (att,) = DevToolsAttachment.objects.all()
        self.assertEqual((att.name, bytes(att.data), att.size), ('q3.pdf', b'', 0))
        self.assertEqual(str(att.conversation_id), res.json()['id'])

    def test_over_size_is_400(self):
        many = {
            'client_id': str(uuid.uuid4()),
            'messages': [message(minutes=i) for i in range(201)],
        }
        self.assertEqual(self.sync(many).status_code, 400)
        big = {'client_id': str(uuid.uuid4()), 'messages': [message('x' * 1_000_001)]}
        self.assertEqual(self.sync(big).status_code, 400)
        self.assertFalse(DevToolsConversation.objects.exists())

    # Review: a rename or pin made on the web was undone by the next message from the desktop.
    def test_a_sync_naming_no_title_or_pin_keeps_hosted_s(self):
        cid = str(uuid.uuid4())
        self.sync({'client_id': cid, 'title': 'Monads', 'pinned': True})
        self.sync({'client_id': cid, 'messages': [message()]})
        conv = DevToolsConversation.objects.get()
        self.assertEqual((conv.title, conv.pinned, conv.messages.count()), ('Monads', True, 1))
        self.sync({'client_id': cid, 'title': '', 'pinned': False})
        conv.refresh_from_db()
        self.assertEqual((conv.title, conv.pinned), ('', False))

    def test_a_long_chat_syncs_in_chunks_into_one_chat(self):
        cid, title = str(uuid.uuid4()), 'x' * 255
        msgs = [message(minutes=i) for i in range(250)]
        for chunk in (msgs[:200], msgs[200:], msgs[150:]):
            res = self.sync({'client_id': cid, 'title': title, 'messages': chunk})
            self.assertEqual(res.status_code, 200, res.content)
        conv = DevToolsConversation.objects.get()
        self.assertEqual((conv.title, conv.messages.count()), (title, 250))

    def test_a_synced_chat_names_no_model(self):
        # No vendor is preselected when the chat is opened (`conversationActions`).
        self.sync({'client_id': str(uuid.uuid4()), 'messages': [message()]})
        self.assertEqual(DevToolsConversation.objects.get().model, '')

    def test_deleting_a_chat_already_deleted_is_done_not_404(self):
        conv = self.sync({'client_id': str(uuid.uuid4())}).json()['id']
        url = f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv}/'
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.delete(url).status_code, 204)
        other = User.objects.create_user('them', 'them@example.com', 'pw')
        M.objects.create(workspace=self.ws, user=other, role=M.Role.MEMBER, status=M.Status.ACTIVE)
        theirs = self.client_class()
        theirs.force_login(other)
        self.assertEqual(theirs.delete(url).status_code, 404)

    def test_a_non_member_is_403(self):
        stranger = self.client_class()
        stranger.force_login(User.objects.create_user('x', 'x@example.com', 'pw'))
        self.assertEqual(self.sync({'client_id': str(uuid.uuid4())}, stranger).status_code, 403)

    def test_hosted_messages_carry_their_client_id(self):
        m = message()
        conv = self.sync({'client_id': str(uuid.uuid4()), 'messages': [m]}).json()['id']
        res = self.client.get(
            f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv}/messages/'
        )
        self.assertEqual(res.json()['messages'][0]['client_id'], m['client_id'])

    def test_the_desktop_routes_are_404(self):
        self.assertEqual(
            self.client.get(
                f'/api/devtools/workspaces/{self.ws.id}/conversations/unsynced/'
            ).status_code,
            404,
        )
        self.assertEqual(self.post('import/', {'cloud_id': str(uuid.uuid4())}).status_code, 404)
        conv = DevToolsConversation.objects.create(owner=self.user, workspace=self.ws)
        self.assertEqual(
            self.post(f'{conv.id}/synced/', {'cloud_id': str(uuid.uuid4())}).status_code, 404
        )


@tag('desktop')
@skipUnless(DESKTOP, 'desktop profile only')
class OnTheDesktop(_Base):
    def setUp(self):
        super().setUp()
        team_link.forget()
        self.addCleanup(team_link.forget)
        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')

    def landing(self, *texts, tag=7, project=None):
        conv = DevToolsConversation.objects.create(
            owner=self.user, workspace=self.ws, project=project, title='t', cloud_workspace_id=tag
        )
        for text in texts:
            DevToolsMessage.objects.create(conversation=conv, role='user', content=text)
        return conv

    def unsynced(self):
        res = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/conversations/unsynced/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_only_landing_chats_of_the_active_workspace_are_listed(self):
        conv = self.landing('hello')
        self.landing('other org', tag=8)
        project = mkproject(owner=self.user, name='P', cloud_workspace_id=7)
        self.landing('project chat', project=project)
        # Ids are given at birth, so two listings at once name the same chat and message.
        self.assertIsNotNone(conv.client_id)
        self.assertIsNotNone(conv.messages.get().client_id)
        (row,) = self.unsynced()
        self.assertEqual(
            (row['id'], row['cloud_id'], row['pending_delete'], row['cloud_workspace_id']),
            (str(conv.id), None, False, 7),
        )
        self.assertEqual([m['content'] for m in row['messages']], ['hello'])
        self.assertEqual(row['client_id'], str(conv.client_id))
        self.assertEqual(row['messages'][0]['client_id'], str(conv.messages.get().client_id))

    def test_synced_messages_are_not_listed_again(self):
        conv = self.landing('hello')
        row = self.unsynced()[0]
        cloud = str(uuid.uuid4())
        self.assertEqual(self.ack(conv, row, cloud).json(), {'ok': True})
        self.assertEqual(self.unsynced(), [])
        DevToolsMessage.objects.create(conversation=conv, role='assistant', content='answer')
        (row,) = self.unsynced()
        self.assertEqual(
            (row['cloud_id'], [m['content'] for m in row['messages']]), (cloud, ['answer'])
        )

    def test_an_import_is_never_synced_back_and_is_idempotent(self):
        cloud, mid = str(uuid.uuid4()), str(uuid.uuid4())
        body = {'cloud_id': cloud, 'title': 'from the web', 'messages': [{
            'cloud_message_id': mid, 'role': 'user', 'content': 'hi', 'model': None,
            'created_at': T0.isoformat(), 'attachments': [{'name': 'a.pdf'}]}]}  # fmt: skip
        first = self.post('import/', body)
        self.assertEqual(first.status_code, 200, first.content)
        again = self.post('import/', body).json()
        self.assertEqual(first.json(), again)
        conv = DevToolsConversation.objects.get(pk=again['id'])
        self.assertEqual(
            (str(conv.cloud_id), str(conv.client_id), conv.cloud_workspace_id), (cloud, cloud, 7)
        )
        self.assertEqual(conv.model, '')
        self.assertEqual(conv.messages.count(), 1)
        self.assertEqual(self.unsynced(), [])
        # A message this computer synced comes back from hosted with its own client id.
        mine = DevToolsMessage.objects.create(
            conversation=conv, role='user', content='mine', client_id=uuid.uuid4(), synced=True
        )
        body['messages'].append(
            {
                **body['messages'][0],
                'cloud_message_id': str(uuid.uuid4()),
                'client_id': str(mine.client_id),
            }
        )
        self.post('import/', body)
        self.assertEqual(conv.messages.count(), 2)

    def test_a_deleted_synced_chat_is_queued_then_purged(self):
        conv = self.landing('hello')
        cloud = str(uuid.uuid4())
        self.ack(conv, self.unsynced()[0], cloud)
        self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv.id}/')
        listed = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/conversations/').json()
        self.assertEqual(listed, [])
        (row,) = self.unsynced()
        self.assertEqual((row['pending_delete'], row['messages']), (True, []))
        self.post(f'{conv.id}/synced/', {'cloud_id': cloud, 'deleted': True})
        self.assertFalse(DevToolsConversation.objects.filter(pk=conv.pk).exists())

    def test_the_list_says_what_has_not_synced(self):
        conv = self.landing('hello')
        (row,) = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/conversations/').json()
        self.assertEqual((row['cloud_id'], row['unsynced']), (None, True))
        self.ack(conv, self.unsynced()[0], str(uuid.uuid4()))
        (row,) = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/conversations/').json()
        self.assertEqual(row['unsynced'], False)

    def ack(self, conv, row, cloud):
        """What the page records once hosted took `row`: its messages, and the head it sent."""
        head = {k: row[k] for k in ('title', 'pinned') if row[k] is not None}
        ids = [m['client_id'] for m in row['messages']]
        res = self.post(f'{conv.id}/synced/', {'cloud_id': cloud, 'client_ids': ids, **head})
        self.assertEqual(res.status_code, 200, res.content)
        return res

    def test_a_refusal_row_never_holds_a_chat_back(self):
        conv = self.landing('hello')
        self.ack(conv, self.unsynced()[0], str(uuid.uuid4()))
        DevToolsMessage.objects.create(conversation=conv, role='error', content='no turns left')
        self.assertEqual(self.unsynced(), [])
        (row,) = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/conversations/').json()
        self.assertEqual(row['unsynced'], False)

    def test_a_rename_or_pin_syncs_on_its_own_and_a_message_alone_carries_neither(self):
        conv = self.landing('hello')
        cloud = str(uuid.uuid4())
        self.ack(conv, self.unsynced()[0], cloud)
        url = f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv.id}/'
        self.client.patch(url, json.dumps({'title': 'Monads'}), content_type='application/json')
        (row,) = self.unsynced()
        self.assertEqual((row['title'], row['pinned'], row['messages']), ('Monads', False, []))
        self.ack(conv, row, cloud)
        self.assertEqual(self.unsynced(), [])
        self.client.patch(f'{url}toggle-pin/')
        (row,) = self.unsynced()
        self.assertEqual((row['title'], row['pinned']), ('Monads', True))
        self.ack(conv, row, cloud)
        DevToolsMessage.objects.create(conversation=conv, role='assistant', content='answer')
        (row,) = self.unsynced()
        self.assertEqual((row['title'], row['pinned']), (None, None))
        self.assertEqual([m['content'] for m in row['messages']], ['answer'])

    # Review: deleted while its first sync was in flight, the hosted copy lived on for good.
    def test_deleted_during_its_first_sync_hosted_is_still_told(self):
        conv = self.landing('hello')
        (row,) = self.unsynced()
        self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv.id}/')
        cloud = str(uuid.uuid4())
        self.ack(conv, row, cloud)
        (row,) = self.unsynced()
        self.assertEqual(
            (row['cloud_id'], row['pending_delete'], row['messages']), (cloud, True, [])
        )
        self.post(f'{conv.id}/synced/', {'cloud_id': cloud, 'deleted': True})
        self.assertFalse(DevToolsConversation.objects.filter(pk=conv.pk).exists())

    def test_the_hosted_route_is_404(self):
        self.assertEqual(self.post('sync/', {'client_id': str(uuid.uuid4())}).status_code, 404)
