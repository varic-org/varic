"""A model id typed in the picker ("Use a model ID…") is saved for a vendor even when no list
holds it -- a wrong one fails when it runs, with the provider's error -- while a model on the
user's own server is refused until it passes Test server (D2). Agents, chat, workflow agent
steps and harness roles alike. It always carries its vendor and runs there (R602): an agent in
its `provider` column, every other surface as `<provider>/<id>`.

Run: infra/scripts/backend_tests.sh devtools.tests.test_typed_model_ids
     SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_typed_model_ids"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import tag
from ninja.errors import HttpError

from agentbuilder.api_workflow import _validate_agent_models
from agentbuilder.schemas import NodeSchema
from devtools import model_catalog_gen as catalog
from devtools import providers, utility_llm, vendor_route
from devtools.api.chat_input import _dialect_for as chat_dialect
from devtools.api.chat_modes import _resolve_chat_model
from devtools.api.harnesses import _validate_harness_models
from devtools.models import Agent
from devtools.tests.test_cloud_agents import AgentCase

TYPED = 'gpt-5.7-unreleased'
OPENAI_TYPED = f'openai/{TYPED}'
GEMINI_TYPED = 'google/gemini-9-pro'
LIT = mock.patch.dict(os.environ, {'VARIC_HTTP_PROVIDERS': 'openai',
                                   'VARIC_HTTP_SURFACES': 'chat,agent'})  # fmt: skip
SERVER = {'base_url': 'https://model1.example', 'checks': {'v': 2, 'models': {
    'qwen': {'verdict': 'ready'}, 'llama': {'verdict': 'not_ready'}}}}  # fmt: skip
ON_SERVER = mock.patch('devtools.agents_login._server', lambda ctx, model='': SERVER)


@tag('desktop')
class AgentTypedModelTests(AgentCase):
    def create(self, provider, model, name='Typed'):
        return self.post('/api/agents/', {'name': name, 'project_id': self.project.id,
                                          'provider': provider, 'model': model})  # fmt: skip

    def patch(self, body):
        return self.client.patch(f'/api/agents/{self.agent["id"]}/', data=body,
                                 content_type='application/json')  # fmt: skip

    def test_an_unlisted_vendor_id_is_saved_as_typed(self):
        r = self.create('openai', TYPED)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Agent.objects.get(pk=r.json()['id']).model, TYPED)
        r = self.patch({'provider': 'anthropic', 'model': 'claude-opus-9'})
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_typed_id_has_no_spaces(self):
        r = self.create('openai', 'gpt 5.7')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('no spaces', r.json()['detail'])

    def test_an_untested_model_on_the_own_server_is_refused_and_a_tested_one_saved(self):
        with ON_SERVER:
            for model in ('llama', 'never-tested'):
                r = self.create('endpoint', model, name=f'Own {model}')
                self.assertEqual(r.status_code, 400, r.content)
                self.assertIn('Test server', r.json()['detail'])
            r = self.patch({'provider': 'endpoint', 'model': 'llama'})
            self.assertEqual(r.status_code, 400, r.content)
            self.assertEqual(self.create('endpoint', 'qwen', name='Own qwen').status_code, 200)

    def test_an_edit_that_leaves_the_model_alone_is_not_rechecked(self):
        Agent.objects.filter(pk=self.agent['id']).update(provider='endpoint', model='llama')
        with ON_SERVER:
            r = self.patch({'name': 'Renamed'})
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_whole_draft_with_the_same_model_saves_and_a_changed_one_is_checked(self):
        Agent.objects.filter(pk=self.agent['id']).update(provider='endpoint', model='llama')
        with ON_SERVER:  # llama no longer passes Test server; the form sends every field
            r = self.patch({'name': 'Renamed', 'provider': 'endpoint', 'model': 'llama'})
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(Agent.objects.get(pk=self.agent['id']).name, 'Renamed')
            r = self.patch({'name': 'Again', 'provider': 'endpoint', 'model': 'never-tested'})
            self.assertEqual(r.status_code, 400, r.content)


@tag('desktop')
class SurfaceTypedModelTests(AgentCase):
    def test_a_harness_role_takes_a_typed_id_with_its_vendor_but_not_a_bare_or_malformed_one(self):
        _validate_harness_models(OPENAI_TYPED, 'claude-opus-4-8', {'bughunter': GEMINI_TYPED})
        for bad in ('gemini-9-pro', 'openai/gpt 5.7', '', 'openai/' + 'x' * 100, 'openrouter/x/y'):
            with self.subTest(bad=bad), self.assertRaises(HttpError):
                _validate_harness_models(bad, None, None)

    def test_a_typed_gemini_role_resolves_to_google_on_pi(self):
        self.assertEqual(catalog.provider_for(GEMINI_TYPED), 'google')
        self.assertEqual(catalog.dialect_for(GEMINI_TYPED), 'pi')
        self.assertEqual(catalog.vendor_model(GEMINI_TYPED), 'gemini-9-pro')

    def test_the_prefix_never_captures_an_own_server_or_catalog_id(self):
        self.assertEqual(catalog.provider_for('endpoint/qwen'), 'endpoint')
        for row in catalog.MODEL_CATALOG:
            self.assertEqual(catalog.provider_for(row['id']), row['provider'])
            self.assertEqual(catalog.vendor_model(row['id']), row['id'])
        self.assertIsNone(catalog.provider_for('openrouter/anthropic/claude-x'))

    def test_the_prefixes_are_the_vendors_the_picker_offers_a_typed_id(self):
        # The app's `splitTyped` takes a registry vendor that has an API key and is not hidden.
        offered = {p for p in providers.keyed() if not providers.BY_ID[p].get('hidden')}
        self.assertEqual(offered, {r['provider'] for r in catalog.MODEL_CATALOG})

    def test_chat_runs_a_typed_openai_id_on_openai(self):
        self.assertEqual(_resolve_chat_model(OPENAI_TYPED, self.project), OPENAI_TYPED)
        self.assertEqual(chat_dialect(OPENAI_TYPED), 'codex')
        with LIT:
            self.assertEqual(vendor_route.elect(self.project, OPENAI_TYPED, 'chat'), 'openai')

    def test_a_workflow_agent_step_saves_and_routes_a_typed_id_to_its_vendor(self):
        node = NodeSchema(id='a', type='agent', position={'x': 0, 'y': 0},
                          config={'label': 'A', 'cfg': {'model': OPENAI_TYPED}})  # fmt: skip
        _validate_agent_models([node])
        with LIT:
            route = utility_llm.route(self.project, OPENAI_TYPED, 'agent')
        self.assertEqual((route.provider, route.model), ('openai', OPENAI_TYPED))

    def test_the_run_gate_passes_a_typed_vendor_id_and_refuses_an_untested_own_model(self):
        with mock.patch.object(
            vendor_route, 'served', lambda project, workspace=None, model='': SERVER
        ):
            self.assertEqual(vendor_route.untested(self.project, OPENAI_TYPED), '')
            self.assertEqual(vendor_route.untested(self.project, 'endpoint/qwen'), '')
            self.assertIn('Test server', vendor_route.untested(self.project, 'endpoint/llama'))
            self.assertIn(
                'Test server', vendor_route.untested(self.project, 'endpoint/never-tested')
            )
