"""Retry on a WORKSPACE chat (no project) answers the stored message too: one user row (R137).

infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_retry_workspace
infra/scripts/backend_tests.sh devtools.tests.test_chat_retry_workspace
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import workspace_keys
from ..factories import workspace_for
from ..models import DevToolsConversation, DevToolsMessage
from .test_chat_all_models import frames, shipped
from .test_chat_any_provider import LUNA


@tag('desktop')
class RetryOnAWorkspaceChat(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ws', 'ws@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        patcher = patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''})
        patcher.start()
        self.addCleanup(patcher.stop)
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            workspace_keys.save(self.user, self.ws, 'openai', 'sk-oai-ws')

    def test_a_retry_after_a_failed_turn_leaves_one_user_row(self):
        conv = DevToolsConversation.objects.create(owner=self.user, workspace=self.ws, title='t')
        DevToolsMessage.objects.create(conversation=conv, role='user', content='what is a monad?')
        DevToolsMessage.objects.create(conversation=conv, role='error', content='upstream down')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            res = self.client.post(
                f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
                data=json.dumps(
                    {'message': 'what is a monad?', 'model': LUNA, 'conversation_id': str(conv.id)}
                ),
                content_type='application/json',
            )
            self.assertTrue(frames(res)[-1].get('done'))
        self.assertEqual(
            list(
                conv.messages.exclude(role='error')
                .order_by('timestamp')
                .values_list('role', flat=True)
            ),
            ['user', 'assistant'],
        )
