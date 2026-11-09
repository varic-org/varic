"""The landing chat's sync, continued (`test_chat_sync_2`): a message too big to ever sync stops
holding its chat behind, and a chat dropped here is one write.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_sync_3   # desktop only
"""

import uuid
from unittest import skipUnless

from django.test import tag

from .. import chat_sync, team_link
from ..models import DevToolsConversation, DevToolsMessage
from .test_chat_sync import DESKTOP, _Base


@tag('desktop')
@skipUnless(DESKTOP, 'desktop profile only')
class _Desktop(_Base):
    def setUp(self):
        super().setUp()
        team_link.forget()
        self.addCleanup(team_link.forget)
        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')
        self.conv = DevToolsConversation.objects.create(
            owner=self.user, workspace=self.ws, title='t', cloud_workspace_id=7
        )
        self.base = f'/api/devtools/workspaces/{self.ws.id}/conversations/'

    def unsynced(self):
        return self.client.get(f'{self.base}unsynced/').json()

    def listed(self):
        (row,) = self.client.get(self.base).json()
        return row

    def held(self):
        """Hosted holds the chat and everything in it so far."""
        self.conv.synced, self.conv.cloud_id = True, uuid.uuid4()
        self.conv.save()
        self.conv.messages.update(synced=True)


class TooBigToSync(_Desktop):
    def test_a_message_over_the_cap_is_marked_once_and_no_longer_holds_the_chat_behind(self):
        DevToolsMessage.objects.create(conversation=self.conv, role='user', content='hello')
        self.held()
        log = DevToolsMessage.objects.create(
            conversation=self.conv, role='user', content='x' * chat_sync.MAX_BYTES
        )
        self.assertTrue(self.listed()['unsynced'])
        (row,) = self.unsynced()
        self.assertEqual((row['messages'], row['too_big'], row['title']), ([], True, None))
        log.refresh_from_db()
        self.assertTrue(log.too_big)
        # Every refresh after: nothing to send, and the chat is not behind.
        self.assertEqual(self.unsynced(), [])
        self.assertFalse(self.listed()['unsynced'])

    def test_the_rest_of_the_chat_still_goes(self):
        DevToolsMessage.objects.create(
            conversation=self.conv, role='user', content='x' * chat_sync.MAX_BYTES
        )
        DevToolsMessage.objects.create(conversation=self.conv, role='assistant', content='ok')
        (row,) = self.unsynced()
        self.assertEqual([m['content'] for m in row['messages']], ['ok'])
        self.assertTrue(row['too_big'])

    def test_one_that_fits_is_sent_and_not_marked(self):
        DevToolsMessage.objects.create(
            conversation=self.conv, role='user', content='x' * (chat_sync.FITS - 1024)
        )
        (row,) = self.unsynced()
        self.assertEqual((len(row['messages']), row['too_big']), (1, False))


class DroppedHereInOneWrite(_Desktop):
    def test_a_chat_dropped_here_goes_in_one_call_and_hosted_is_never_told(self):
        DevToolsMessage.objects.create(conversation=self.conv, role='user', content='hello')
        self.held()
        res = self.post(f'{self.conv.id}/synced/', {'deleted': True})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(DevToolsConversation.objects.filter(pk=self.conv.pk).exists())
        self.assertEqual(self.unsynced(), [])

    def test_dropping_it_again_is_a_no_op_not_an_error(self):
        self.post(f'{self.conv.id}/synced/', {'deleted': True})
        res = self.post(f'{self.conv.id}/synced/', {'deleted': True})
        self.assertEqual(res.status_code, 200, res.content)
