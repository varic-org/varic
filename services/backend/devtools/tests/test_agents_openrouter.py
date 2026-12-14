"""An agent on OpenRouter: its `provider` column says so and its `model` is OpenRouter's own id,
`<vendor>/<model>` (the catalog's one `namespace_id` pattern), never the stored
`openrouter/<vendor>/<model>` form the other surfaces keep. OpenRouter is an agent's login only
when the agent names it, or -- once the provider is shown -- when it is the workspace's default
and the only login there: it is never run silently beside a login the workspace already had.
A turn pi prices at nothing is recorded unpriced, never as $0.

Run: SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_agents_openrouter
     infra/scripts/backend_tests.sh devtools.tests.test_agents_openrouter"""

import json
from pathlib import Path
from unittest import mock

from django.test import override_settings, tag

from devtools import agent_usage, agents_login, execution, providers
from devtools import model_catalog_gen as catalog
from devtools.models import Agent, DevToolsHarness, ProjectCredential

from .test_cloud_agents import AgentCase, _bearer

CLAUDE = 'anthropic/claude-sonnet-4.5'
GATEWAY = f'openrouter/{CLAUDE}'
CASES = json.loads((Path(__file__).parents[3] / 'model_id_cases.json').read_text())['cases']
SHOWN = mock.patch.dict(providers.BY_ID['openrouter'], {'hidden': False})
HIDDEN = mock.patch.dict(providers.BY_ID['openrouter'], {'hidden': True})


class Case(AgentCase):
    def create(self, model, provider='openrouter', name='Typed'):
        return self.post('/api/agents/', {'name': name, 'project_id': self.project.id,
                                          'provider': provider, 'model': model})  # fmt: skip

    def ctx(self):
        return execution.of_agent(Agent.objects.get(pk=self.agent['id']))


@tag('desktop')
class TheModelAnAgentIsSavedWith(Case):
    def test_openrouters_own_id_is_kept_as_given_beside_its_provider(self):
        for n, model in enumerate((CLAUDE, 'meta-llama/llama-3.3-70b-instruct:free',
                                   'openrouter/auto', 'acme-labs/newer-than-any-list')):  # fmt: skip
            r = self.create(model, name=f'A{n}')
            self.assertEqual(r.status_code, 200, r.content)
            saved = Agent.objects.get(pk=r.json()['id'])
            self.assertEqual((saved.provider, saved.model), ('openrouter', model))

    def test_it_is_the_one_shared_pattern_that_judges_it(self):
        # Every namespace case, with the prefix off: what the picker hands an agent.
        seen = set()
        for n, case in enumerate(c for c in CASES if c['id'].startswith('openrouter/')):
            model = case['id'].removeprefix('openrouter/')
            if not model or len(model) > 200:
                continue
            with self.subTest(model=model):
                status = self.create(model, name=f'C{n}').status_code
                self.assertEqual(status == 200, bool(catalog.typed(case['id'])), model)
                seen.add(status)
        self.assertEqual(seen, {200, 400})

    def test_a_bare_name_is_refused_in_words(self):
        r = self.create('claude-sonnet-4-5')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('A model ID on OpenRouter is vendor/model', r.json()['detail'])

    def test_the_stored_form_of_other_surfaces_is_refused_in_words(self):
        r = self.create(GATEWAY)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('without "openrouter/"', r.json()['detail'])

    def test_a_chats_own_model_for_one_turn_is_held_to_the_same_form(self):
        url = f'/api/agents/{self.agent["id"]}/turns/'
        for model, said in (
            (GATEWAY, 'without "openrouter/"'),
            ('claude-sonnet-4-5', 'is vendor/model'),
        ):
            r = self.post(url, {'prompt': 'hi', 'settings': {'model': model}})
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn(said, r.json()['detail'])
        r = self.post(url, {'prompt': 'hi', 'settings': {'model': CLAUDE}})
        self.assertEqual(r.status_code, 200, r.content)

    def test_another_providers_id_is_not_judged_by_it(self):
        self.assertEqual(self.create('gpt-5.7-unreleased', provider='openai').status_code, 200)

    @override_settings(PUBLIC_APP_URL='https://varic.test')
    def test_a_worker_is_handed_the_id_whole_and_the_relay_never_the_key(self):
        Agent.objects.filter(pk=self.agent['id']).update(model=CLAUDE)
        self.turn()
        res = self.client.get(f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box))
        spec = res.json()
        self.assertEqual(
            (spec['agent']['provider'], spec['agent']['model']), ('openrouter', CLAUDE)
        )
        self.assertEqual(spec['login']['llm_base_urls'],
                         {'openrouter': 'https://varic.test/llm/openrouter/v1'})  # fmt: skip
        self.assertNotIn('sk-or-test', res.content.decode())

    def test_a_turn_keeps_the_provider_it_ran_on_when_the_agent_moves_to_another(self):
        started = self.turn()
        queued = self.client.get(f'/api/agents/turns/{started["turn_id"]}/').json()
        self.assertNotIn('provider', queued['settings'])  # not run yet: the agent's of now
        self.client.get(f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box))
        Agent.objects.filter(pk=self.agent['id']).update(provider='openai', model='gpt-5.7')
        ran = self.client.get(f'/api/agents/turns/{started["turn_id"]}/').json()
        self.assertEqual(ran['settings']['provider'], 'openrouter')


@tag('desktop')
class TheLoginAnAgentWithNoProviderRunsOn(Case):
    """`AgentCase` holds an OpenRouter key and nothing else."""

    def writes_on(self, model):
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-writer', name='Writer', owner=self.user, worker_model=model,
            review_model=model, agent_models={},
        )  # fmt: skip
        self.project.save(update_fields=['harness'])

    def also_holds(self, provider, key):
        cred = ProjectCredential.objects.get(project=self.project)
        cred.extra_provider_keys = {**cred.extra_provider_keys, provider: key}
        cred.save()

    def offered(self):
        return {p['id']: p['default'] for p in agents_login.offered(self.ctx())}

    def test_hidden_it_is_not_offered_and_nobodys_default_though_one_on_it_still_runs(self):
        self.writes_on(GATEWAY)
        with HIDDEN:
            self.assertEqual(self.offered(), {})
            self.assertEqual(agents_login.pick(self.ctx(), ''), '')
            self.assertEqual(agents_login.pick(self.ctx(), 'openrouter'), 'openrouter')

    def test_shown_and_the_only_login_here_it_is_the_default_the_workspace_chose(self):
        self.writes_on(GATEWAY)
        with SHOWN:
            self.assertEqual(self.offered(), {'openrouter': True})
            self.assertEqual(agents_login.pick(self.ctx(), ''), 'openrouter')

    def test_shown_beside_another_login_it_is_offered_and_never_the_silent_default(self):
        self.writes_on(GATEWAY)
        self.also_holds('google', 'AIza-held-key-0123456789')
        with SHOWN:
            self.assertEqual(self.offered(), {'openrouter': False, 'google': False})
            self.assertEqual(agents_login.pick(self.ctx(), ''), '')
            self.assertEqual(agents_login.pick(self.ctx(), 'openrouter'), 'openrouter')

    def test_shown_it_does_not_take_the_default_from_the_vendor_the_workspace_writes_on(self):
        self.writes_on('gemini-3.6-flash')
        self.also_holds('google', 'AIza-held-key-0123456789')
        writer = catalog.provider_for('gemini-3.6-flash')
        for shown in (SHOWN, HIDDEN):
            with shown:
                self.assertEqual(agents_login.pick(self.ctx(), ''), writer)
        with SHOWN:
            self.assertEqual(self.offered(), {'openrouter': False, writer: True})

    def test_shown_with_no_default_chosen_holding_its_key_makes_it_nobodys_default(self):
        with SHOWN:
            self.assertEqual(self.offered(), {'openrouter': False})
            self.assertEqual(agents_login.pick(self.ctx(), ''), '')

    def test_with_no_provider_and_no_default_to_follow_it_is_told_to_pick_one(self):
        from devtools import agents

        self.writes_on(GATEWAY)
        self.also_holds('google', 'AIza-held-key-0123456789')
        Agent.objects.filter(pk=self.agent['id']).update(provider='')
        agent = Agent.objects.get(pk=self.agent['id'])
        with SHOWN:
            why = str(agents.refusal(agent, {'model': agent.model}))
        self.assertEqual(why, agents_login.no_login(self.ctx(), ''))
        self.assertIn('Pick a provider for this agent in its settings.', why)
        self.assertNotIn('model login', why)

    def test_a_named_provider_with_no_login_is_named_as_the_app_names_it(self):
        ProjectCredential.objects.filter(project=self.project).delete()
        ctx = self.ctx()
        self.assertIn('no OpenRouter login', agents_login.no_login(ctx, 'openrouter'))
        self.assertIn('Connect an AI provider', agents_login.no_login(ctx, ''))


@tag('desktop')
class TheRoutersQuickModel(Case):
    def test_on_openrouter_it_is_the_agents_own_model_never_one_nobody_chose(self):
        from devtools import agents_router

        with mock.patch.object(agents_login, 'list_models', side_effect=AssertionError('listed')):
            for model in ('acme/m:free', CLAUDE):
                self.assertEqual(agents_router.fast(self.ctx(), 'openrouter', model), model)

    def test_with_no_model_of_its_own_the_router_says_so_and_asks_nobody(self):
        from devtools import agents_router, decide

        agent = Agent.objects.get(pk=self.agent['id'])
        agent.model = ''
        routes = [{'agent_id': agent.id, 'name': 'Helper', 'description': 'everything'}]
        with (
            mock.patch.object(decide, 'which', return_value=('', '', '')),
            mock.patch('llm_core.providers.vendor_complete.complete') as asked,
            self.assertRaisesRegex(ValueError, 'has no model for its router'),
        ):
            agents_router.classify(agent, {'routes': routes}, 'hi')
        asked.assert_not_called()

    def test_a_catalog_provider_still_gets_its_fast_tier(self):
        from devtools import agents_router

        rows = [{'id': m['id'], 'name': m['id']} for m in catalog.models_for_provider('google')]
        with mock.patch('agents_core.models.fetch', return_value=rows):
            self.also_google()
            got = agents_router.fast(self.ctx(), 'google', 'gemini-3.1-pro-preview')
        aux = [m['id'] for m in catalog.models_for_provider('google') if m.get('auxiliary')]
        self.assertIn(got, aux)

    def also_google(self):
        cred = ProjectCredential.objects.get(project=self.project)
        cred.extra_provider_keys = {
            **cred.extra_provider_keys,
            'google': 'AIza-held-key-0123456789',
        }
        cred.save()


@tag('desktop')
class WhatATurnCost(Case):
    def test_a_turn_pi_prices_at_nothing_is_unpriced_not_free(self):
        for usage in ({'input': 7, 'output': 1, 'cached': 0, 'cost': 0, 'model': CLAUDE},
                      {'input': 7, 'output': 1, 'model': CLAUDE}):  # fmt: skip
            with self.assertNoLogs('llm_core.catalog.pricing', 'WARNING'):
                cost, by = agent_usage._price(CLAUDE, usage, 7, 1, 0, 'openrouter')
            self.assertIsNone(cost)
            self.assertEqual(by, agent_usage.PricedBy.NONE)

    def test_a_cost_the_harness_states_is_kept(self):
        cost, by = agent_usage._price(CLAUDE, {'cost': 0.0123}, 7, 1, 0)
        self.assertEqual((float(cost), by), (0.0123, agent_usage.PricedBy.HARNESS))

    def test_a_cost_the_gateway_billed_is_the_vendors_even_at_zero(self):
        for billed in (0.0042, 0):
            usage = {'input': 7, 'output': 1, 'cost': billed, 'cost_source': 'vendor'}
            cost, by = agent_usage._price(CLAUDE, usage, 7, 1, 0, 'openrouter')
            self.assertEqual((float(cost), by), (billed, agent_usage.PricedBy.VENDOR))

    def test_a_gateway_that_never_said_leaves_the_turn_unpriced(self):
        usage = {'input': 7, 'output': 1, 'cost': None, 'model': CLAUDE}
        self.assertEqual(agent_usage._price(CLAUDE, usage, 7, 1, 0, 'openrouter'),
                         (None, agent_usage.PricedBy.NONE))  # fmt: skip
