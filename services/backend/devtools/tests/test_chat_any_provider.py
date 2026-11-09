"""A chat that names no model runs on the AI chosen for its scope -- the project's harness, or
with no project the workspace's -- of any vendor, never on a vendor nobody chose. Nothing
chosen is refused before any row, in words that name no vendor, whatever keys are saved: a
saved key is not a choice (R577; R586 as amended).

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_any_provider
    infra/scripts/backend_tests.sh devtools.tests.test_chat_any_provider
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import model_catalog_gen, workspace_keys
from ..api.chat_modes import NO_CHAT_MODEL, no_ai
from ..factories import builtin_harness, mkproject, workspace_for
from ..models import DevToolsConversation, DevToolsHarness, DevToolsMessage, WorkspaceCredential
from .test_chat_all_models import SERVED, _Chat, frames, shipped

HAIKU = model_catalog_gen.model_for_tier('cheap', 'anthropic')
LUNA = model_catalog_gen.model_for_tier('cheap', 'openai')
GEMINI_LITE = model_catalog_gen.model_for_tier('cheap', 'google')


@tag('desktop')
class WorkspaceChat(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ws', 'ws@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        # The hosted platform key is a server's, not this workspace's connection.
        patcher = patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''})
        patcher.start()
        self.addCleanup(patcher.stop)

    def keys(self, **keys):
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            for provider, key in keys.items():
                workspace_keys.save(self.user, self.ws, provider, key)

    def default(self):
        res = self.client.get(f'/api/devtools/harnesses/?workspace_id={self.ws.id}')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()['chat_default_model']

    def send(self, model=''):
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/chat/stream/',
            data=json.dumps({'message': 'what is a monad?', 'model': model}),
            content_type='application/json',
        )

    def choose(self, harness):
        self.ws.harness = harness
        self.ws.save(update_fields=['harness'])

    def test_nothing_connected_is_refused_without_naming_a_vendor_before_any_row(self):
        with shipped():
            self.assertEqual(self.default(), '')
            res = self.send('')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], no_ai())
        self.assertNotIn('Anthropic', no_ai() + no_ai(held=True))
        self.assertFalse(DevToolsConversation.objects.exists())
        self.assertFalse(DevToolsMessage.objects.exists())

    def test_a_saved_key_is_not_a_choice(self):
        # Something is connected, nothing is chosen: refused, and the key is not run.
        self.keys(openai='sk-oai-ws')
        with shipped():
            self.assertEqual(self.default(), '')
            res = self.send('')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], no_ai(held=True))
        self.assertFalse(DevToolsConversation.objects.exists())

    def test_a_model_picked_by_name_still_runs_with_nothing_chosen(self):
        self.keys(openai='sk-oai-ws')
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            res = self.send(LUNA)
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
            got = frames(res)
        self.assertEqual(got[-1]['model_used'], LUNA)

    def test_the_workspaces_chosen_openai_is_the_default_and_answers_there(self):
        self.keys(openai='sk-oai-ws')
        self.choose(builtin_harness('codex'))
        with VendorStub() as stub, shipped(VARIC_OPENAI_BASE_URL=stub.url):
            self.assertEqual(self.default(), LUNA)
            res = self.send('')
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
            got = frames(res)
        self.assertTrue(''.join(f.get('delta', '') for f in got), got)
        self.assertEqual(got[-1]['model_used'], LUNA)

    def test_the_workspaces_chosen_gemini_is_the_default(self):
        self.keys(google='AIza-ws')
        self.choose(builtin_harness('gemini'))
        with shipped():
            self.assertEqual(self.default(), GEMINI_LITE)

    def test_a_chosen_ai_never_falls_onto_another_vendors_key(self):
        # Chosen Claude, holding only OpenAI: no default; the server's own key never pays.
        self.keys(openai='sk-oai-ws')
        self.choose(builtin_harness('claude'))
        with shipped(), patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-platform'}):
            self.assertEqual(self.default(), '')

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_the_workspaces_server_chosen_and_tested_is_the_default_and_answers_there(self):
        with VendorStub() as stub, shipped():
            row, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
            row.endpoint = {'base_url': stub.url, 'auth_token': 't', 'models': ['stub-model'],
                            'checks': {'v': 2, 'models': {'stub-model': {'verdict': 'ready'}}}}  # fmt: skip
            row.save()
            self.choose(DevToolsHarness.objects.create(
                id='ws-server', name='My model', owner=self.user, worker_model=SERVED,
                review_model=SERVED, agent_models={},
            ))  # fmt: skip
            self.assertEqual(self.default(), SERVED)
            res = self.send('')
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b'')[:300])
            got = frames(res)
        self.assertEqual(got[-1]['model_used'], SERVED)


class ProjectChat(_Chat, TestCase):
    def setUp(self):
        self.user = User.objects.create_user('hosted', 'h@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(name='Cloud', owner=self.user, github_repo='acme/web')

    def test_no_ai_chosen_is_refused_by_name_whatever_keys_it_holds(self):
        project = mkproject(name='None', owner=self.user, github_repo='acme/none', harness=None)
        self.keys(project, openai='sk-oai-mine')
        with shipped(), patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''}):
            res = self.send(project, '')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()['detail'], NO_CHAT_MODEL)
        self.assertFalse(DevToolsConversation.objects.exists())

    def test_its_chosen_openai_is_the_default(self):
        project = mkproject(name='O', owner=self.user, github_repo='acme/o', harness_id='codex')
        self.keys(project, openai='sk-oai-mine')
        with shipped():
            self.assertEqual(self.roster(project)['chat_default_model'], LUNA)
