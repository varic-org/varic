"""A desktop landing chat spends only the hosted workspace it was made in (`chat_stream._turn`):
one tagged for another workspace stays shut after a switch, before any row is written.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_landing_workspace
"""

import json
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from .. import team_link
from ..factories import workspace_for
from ..models import DevToolsConversation, DevToolsMessage
from .test_chat_sync import DESKTOP


@tag('desktop')
@skipUnless(DESKTOP, 'desktop profile only')
class LandingChatSpendsItsOwnWorkspaceTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        team_link.forget()
        self.addCleanup(team_link.forget)
        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')

    def send(self, tagged):
        conv = DevToolsConversation.objects.create(
            owner=self.user, workspace=self.ws, title='t', cloud_workspace_id=tagged
        )
        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': ''}):
            res = self.client.post(
                f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
                data=json.dumps({'message': 'hi', 'model': 'claude-haiku-4-5',
                                 'conversation_id': str(conv.id)}),
                content_type='application/json',
            )  # fmt: skip
        return res

    def test_a_chat_made_under_another_workspace_is_not_found_and_writes_nothing(self):
        res = self.send(tagged=8)
        self.assertEqual(res.status_code, 404, res.content)
        self.assertFalse(DevToolsMessage.objects.exists())

    def test_a_chat_made_under_the_active_workspace_gets_past_the_guard(self):
        res = self.send(tagged=7)
        self.assertNotEqual(res.status_code, 404, res.content)
