"""A long workspace (landing) chat compacts on the workspace's AI and keys, as its turns run:
the workspace's default when the chat names no model, and the workspace's key -- never a
refusal for want of a project.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_landing_compaction
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_landing_compaction
"""

import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from llm_core import vendor_complete
from llm_core.providers.base import CompletionResult

from .. import api
from ..factories import builtin_harness, workspace_for
from ..models import DevToolsConversation, DevToolsMessage, WorkspaceCredential

_LIT = {'VARIC_HTTP_PROVIDERS': 'openai', 'VARIC_HTTP_SURFACES': 'chat'}


class ALandingChatCompactsOnTheWorkspace(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, _LIT)
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

        def answer(provider, model, key, prompt, **kw):
            self.calls.append((provider, model, key))
            return CompletionResult('- the summary', model, 10, 5)

        fake = patch.object(vendor_complete, 'complete', side_effect=answer)
        fake.start()
        self.addCleanup(fake.stop)
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.ws.harness = builtin_harness('codex')
        self.ws.save()
        cred, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
        cred.extra_provider_keys = {'openai': 'sk-team-openai'}
        cred.save()

    def test_the_default_model_chat_compacts_with_the_workspace_key(self):
        conv = DevToolsConversation.objects.create(
            title='c', owner=self.user, workspace=self.ws, model=''
        )
        for _ in range(5):
            for role in ('user', 'assistant'):
                DevToolsMessage.objects.create(
                    conversation=conv, role=role, content='x' * 12_000, timestamp=timezone.now()
                )
        DevToolsMessage.objects.create(
            conversation=conv, role='user', content='next', timestamp=timezone.now()
        )
        api._build_messages_list(conv)
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, '- the summary')
        self.assertEqual(self.calls, [('openai', 'gpt-5.6-luna', 'sk-team-openai')])

    def test_an_empty_summary_is_not_saved_and_the_full_history_goes_on(self):
        vendor_complete.complete.side_effect = lambda *a, **k: CompletionResult('  ', 'm', 10, 0)
        conv = DevToolsConversation.objects.create(
            title='c', owner=self.user, workspace=self.ws, model=''
        )
        for _ in range(5):
            for role in ('user', 'assistant'):
                DevToolsMessage.objects.create(
                    conversation=conv, role=role, content='x' * 12_000, timestamp=timezone.now()
                )
        DevToolsMessage.objects.create(
            conversation=conv, role='user', content='next', timestamp=timezone.now()
        )
        sent = api._build_messages_list(conv)
        conv.refresh_from_db()
        self.assertEqual((conv.compact_summary, conv.compaction_log), ('', []))
        self.assertIsNone(conv.compact_through_id)
        self.assertEqual(len(sent), 11)
