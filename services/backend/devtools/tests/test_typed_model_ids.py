"""A model id typed in the picker ("Use a model ID…") is saved for a vendor even when no list
holds it -- a wrong one fails when it runs, with the provider's error -- while a model on the
user's own server is refused until it passes Test server (D2). Agents, chat, workflow agent
steps and harness roles alike. It always carries its vendor and runs there (R602): an agent in
its `provider` column, every other surface as `<provider>/<id>`.

Run: infra/scripts/backend_tests.sh devtools.tests.test_typed_model_ids
     SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_typed_model_ids"""

import json
import os
from pathlib import Path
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
from devtools.api.harnesses import _known, _validate_harness_models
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
#: One table of id -> what it names, read by the runner's and the app's suites too.
CASES = json.loads((Path(__file__).parents[3] / 'model_id_cases.json').read_text())['cases']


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
        _validate_harness_models('openrouter/x/y', None, None)
        for bad in (
            'gemini-9-pro',
            'openai/gpt 5.7',
            '',
            'openai/' + 'x' * 100,
            'openrouter/x',
            'openrouter/x/' + 'y' * 100,
        ):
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

    def test_every_plane_reads_a_stored_id_the_same_way(self):
        for case in CASES:
            mid, provider = case['id'], case['provider']
            with self.subTest(id=mid):
                self.assertEqual(catalog.provider_for(mid), provider)
                self.assertEqual(catalog.vendor_model(mid), case['model'])
                self.assertEqual(
                    catalog.typed(mid), (provider, case['model']) if case['typed'] else None
                )
                if provider:
                    self.assertEqual(catalog.dialect_for(mid), case['dialect'])
                    self.assertTrue(catalog.supported_by_runtime(mid, case['dialect']))
                # Acceptance is the surface's own answer: a harness role takes every storable id.
                self.assertEqual(_known(mid), case['storable'])

    def test_a_reserved_namespace_is_a_keyed_provider_and_never_a_typed_vendor(self):
        # "Use a model ID…" offers the catalog's vendors (the app's `TYPED_VENDORS`). A
        # namespace is a registry provider too, but its ids are its own list's, never typed.
        vendors = {r['provider'] for r in catalog.MODEL_CATALOG}
        self.assertEqual(set(catalog.NAMESPACES), {'openrouter'})
        self.assertLessEqual(set(catalog.NAMESPACES), set(providers.keyed()))
        self.assertEqual(set(providers.keyed()) - set(catalog.NAMESPACES), vendors)

    def test_a_project_is_not_pinned_to_a_namespace_and_the_refusal_says_so(self):
        refusal = catalog.provider_pin_error('openrouter')
        self.assertIn('cannot be pinned', refusal)
        self.assertNotIn('Unknown provider', refusal)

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
