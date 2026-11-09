"""The landing chat's sync, continued (`test_chat_sync`): a chat its author deleted on hosted,
a rename or pin made while a sync is in flight, a chat dropped here unsent, and the one size
cap the three planes share.

    infra/scripts/backend_tests.sh devtools.tests.test_chat_sync_2          # hosted half
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_sync_2   # desktop half
"""

import json
import re
import uuid
from pathlib import Path
from unittest import skipIf, skipUnless

from django.test import tag

from .. import chat_sync, team_link
from ..models import DevToolsConversation, DevToolsMessage
from .test_chat_sync import DESKTOP, _Base, message

PAGE = Path(__file__).resolve().parents[4] / (
    'apps/frontend/src/pages/DevToolsPage/ChatTab/cloudSync.ts'
)


class SharedCap(_Base):
    def test_the_server_and_the_page_hold_one_size_cap(self):
        page = re.search(r'MAX_SYNC_BYTES = ([\d_]+)', PAGE.read_text())
        self.assertIsNotNone(page, 'the page names MAX_SYNC_BYTES')
        self.assertEqual(int(page.group(1).replace('_', '')), chat_sync.MAX_BYTES)


@skipIf(DESKTOP, 'hosted profile only')
class GoneOnHosted(_Base):
    def test_a_sync_of_a_chat_its_author_deleted_here_is_410_and_appends_nothing(self):
        cid = str(uuid.uuid4())
        conv_id = self.post('sync/', {'client_id': cid, 'messages': [message()]}).json()['id']
        url = f'/api/devtools/workspaces/{self.ws.id}/conversations/{conv_id}/'
        self.assertEqual(self.client.delete(url).status_code, 204)
        res = self.post('sync/', {'client_id': cid, 'messages': [message('more', minutes=1)]})
        self.assertEqual(res.status_code, 410, res.content)
        self.assertEqual(DevToolsMessage.objects.count(), 1)


@tag('desktop')
@skipUnless(DESKTOP, 'desktop profile only')
class InFlightOnTheDesktop(_Base):
    def setUp(self):
        super().setUp()
        team_link.forget()
        self.addCleanup(team_link.forget)
        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')
        self.conv = DevToolsConversation.objects.create(
            owner=self.user, workspace=self.ws, title='t', cloud_workspace_id=7
        )
        DevToolsMessage.objects.create(conversation=self.conv, role='user', content='hello')
        self.url = f'/api/devtools/workspaces/{self.ws.id}/conversations/{self.conv.id}/'

    def unsynced(self):
        return self.client.get(
            f'/api/devtools/workspaces/{self.ws.id}/conversations/unsynced/'
        ).json()

    def ack(self, row, cloud):
        head = {k: row[k] for k in ('title', 'pinned') if row[k] is not None}
        ids = [m['client_id'] for m in row['messages']]
        res = self.post(f'{self.conv.id}/synced/', {'cloud_id': cloud, 'client_ids': ids, **head})
        self.assertEqual(res.status_code, 200, res.content)

    def test_a_rename_made_while_a_sync_is_in_flight_goes_next(self):
        (sent,) = self.unsynced()
        self.client.patch(
            self.url, json.dumps({'title': 'Monads'}), content_type='application/json'
        )
        self.ack(sent, str(uuid.uuid4()))
        (row,) = self.unsynced()
        self.assertEqual((row['title'], row['messages']), ('Monads', []))

    def test_a_pin_made_while_a_sync_is_in_flight_goes_next(self):
        (sent,) = self.unsynced()
        self.client.patch(f'{self.url}toggle-pin/')
        self.ack(sent, str(uuid.uuid4()))
        (row,) = self.unsynced()
        self.assertEqual(row['pinned'], True)

    def test_a_rename_after_a_message_only_sync_still_goes(self):
        (first,) = self.unsynced()
        cloud = str(uuid.uuid4())
        self.ack(first, cloud)
        DevToolsMessage.objects.create(conversation=self.conv, role='assistant', content='answer')
        (sent,) = self.unsynced()
        self.assertEqual(sent['title'], None)
        self.client.patch(
            self.url, json.dumps({'title': 'Monads'}), content_type='application/json'
        )
        self.ack(sent, cloud)
        (row,) = self.unsynced()
        self.assertEqual((row['title'], row['messages']), ('Monads', []))

    def test_a_chat_dropped_here_unsent_is_purged_without_a_hosted_id(self):
        (sent,) = self.unsynced()
        self.ack(sent, str(uuid.uuid4()))
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        res = self.post(f'{self.conv.id}/synced/', {'deleted': True})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(DevToolsConversation.objects.filter(pk=self.conv.pk).exists())
