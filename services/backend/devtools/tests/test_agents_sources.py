"""DB-GATED: an agent's sources (R777) -- the card's setting, what a turn is told and offered,
and the four tools through the box's tool door. Only the MCP SERVER is faked: the rows, the
resolver, the dial guard and the runtime are the real ones (`llm_core.sources.build`'s `dial`).

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock

from agentbuilder.models import Connection
from devtools import agents, agents_sources, agents_sources_call
from devtools.factories import public_dns
from devtools.models import Agent, AgentTurn, Project
from devtools.tests.test_cloud_agents import AgentCase, _bearer
from llm_core import sources as sources_mod
from llm_core.sources.loop_thread import SyncSession

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop

READS = {'readOnlyHint': True}
DELETES = {'destructiveHint': True}


class _Server:
    """What the owned client would have dialled: `search_issues` is marked read-only,
    `update_issue` destructive, and `tag_issue` says nothing. `answers` are `(text, is_error)`
    (or an exception to raise) given in turn before the echo."""

    def __init__(self, name):
        self.name, self.calls, self.answers = name, [], []
        self._tools = [
            {'name': 'search_issues', 'description': 'Find issues', 'input_schema': {
                'type': 'object', 'properties': {'query': {'type': 'string'}}, 'required': ['query']},
             'annotations': READS},
            {'name': 'update_issue', 'description': 'Change an issue', 'input_schema': {},
             'annotations': DELETES},
            {'name': 'tag_issue', 'description': 'Tag an issue', 'input_schema': {}},
        ]  # fmt: skip

    async def open(self):
        pass

    async def list_tools(self):
        return list(self._tools)

    async def call_tool(self, name, args, timeout):
        self.calls.append((name, dict(args)))
        answer = self.answers.pop(0) if self.answers else (f'{self.name} {name} {args}', False)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def close(self):
        pass


class SourcesCase(AgentCase):
    def setUp(self):
        super().setUp()
        self.servers, self.dialled = {}, []
        real = sources_mod.build

        def dial(source, loop):
            self.dialled.append(source['name'])
            return SyncSession(self.servers[source['name']], loop)

        p = mock.patch.object(sources_mod, 'build', lambda *a, **k: real(*a, dial=dial, **k))
        p.start()
        self.addCleanup(p.stop)
        self.sentry = self.source('Sentry')
        self.linear = self.source('Linear')

    def source(self, name, **cfg):
        c = Connection.objects.create(
            project=self.project, owner=self.user, integration='http', name=name,
            public_config={'transport': 'http', 'url': f'https://mcp.{name.lower()}.dev/mcp', **cfg},
        )  # fmt: skip
        self.servers[name] = _Server(name)
        return c

    def patch(self, sources):
        return self.client.patch(f'/api/agents/{self.agent["id"]}/', data={'sources': sources},
                                 content_type='application/json')  # fmt: skip

    def spec(self):
        self.turn()
        self.work = self.claim()
        r = self.client.get(f'/api/devtools/host/work/{self.work}/agent/', **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def call(self, door, **given):
        url = f'/api/devtools/host/work/{self.work}/agent/tools/'
        return self.post(
            url, {'tool': f'mcp__varic__{door}', 'input': given}, **_bearer(self.box)
        ).json()


class SettingTests(SourcesCase):
    def test_a_new_agent_asks_every_source_read_only_and_a_patch_round_trips(self):
        self.assertEqual(self.agent['sources'], {'ids': None, 'change': []})
        r = self.patch({'ids': [self.sentry.id], 'change': [self.sentry.id]})
        self.assertEqual(r.status_code, 200, r.content)
        want = {'ids': [str(self.sentry.id)], 'change': [str(self.sentry.id)]}
        self.assertEqual(r.json()['sources'], want)
        got = self.client.get('/api/agents/').json()
        self.assertEqual(next(a for a in got if a['id'] == self.agent['id'])['sources'], want)

    def test_an_id_that_is_not_this_projects_is_a_400(self):
        r = self.patch({'ids': [999999], 'change': []})
        self.assertEqual(r.status_code, 400)
        self.assertIn('999999', r.json()['detail'])
        self.assertEqual(self.patch({'ids': 'all'}).status_code, 400)

    def test_a_new_agent_with_another_places_source_is_a_400(self):
        body = {'name': 'Fresh', 'project_id': self.project.id}
        r = self.post('/api/agents/', {**body, 'sources': {'ids': [999999], 'change': []}})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('999999', r.json()['detail'])
        r = self.post('/api/agents/', {**body, 'sources': {'ids': [{}], 'change': []}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sources'], {'ids': [], 'change': []})

    def test_the_card_shows_an_address_this_server_may_not_dial(self):
        self.source('Plain', url='http://mcp.plain.dev/mcp')
        with mock.patch.object(agents_sources.local_box, 'on_this_computer', return_value=False):
            got = self.client.get(f'/api/agents/sources/?project_id={self.project.id}').json()
        self.assertTrue(next(r for r in got if r['name'] == 'Plain')['problem'])

    def test_the_card_lists_the_places_sources_and_why_one_cannot_be_asked(self):
        self.sentry.enabled = False
        self.sentry.save()
        got = self.client.get(f'/api/agents/sources/?project_id={self.project.id}').json()
        self.assertEqual([(r['name'], r['host'], r['problem']) for r in got],
                         [('Sentry', 'mcp.sentry.dev', 'turned off in Integrations'),
                          ('Linear', 'mcp.linear.dev', '')])  # fmt: skip

    def test_the_card_lists_only_sources(self):
        Connection.objects.create(project=self.project, owner=self.user, integration='slack',
                                  name='Slack', public_config={})  # fmt: skip
        got = self.client.get(f'/api/agents/sources/?project_id={self.project.id}').json()
        self.assertEqual([r['name'] for r in got], ['Sentry', 'Linear'])

    def test_detaching_the_project_drops_its_sources(self):
        self.patch({'ids': [self.sentry.id], 'change': [self.sentry.id]})
        agents.leave_project(Project.objects.get(pk=self.project.id), 'detach')
        self.assertEqual(Agent.objects.get(pk=self.agent['id']).sources, {'ids': [], 'change': []})

    def test_resaving_after_a_ticked_source_was_deleted_still_saves(self):
        self.assertEqual(
            self.patch(
                {'ids': [self.sentry.id, self.linear.id], 'change': [self.linear.id]}
            ).status_code,
            200,
        )
        back = self.client.get('/api/agents/').json()
        back = next(a for a in back if a['id'] == self.agent['id'])['sources']
        self.linear.delete()
        r = self.patch(back)  # what the form sends on Save after the delete
        self.assertEqual(r.status_code, 200, r.content)
        r = self.patch({'ids': [*back['ids'], self.sentry.id], 'change': back['change']})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sources'], {'ids': [str(self.sentry.id)], 'change': []})

    def test_a_saved_id_whose_connection_was_deleted_is_ignored(self):
        self.patch({'ids': [self.sentry.id, self.linear.id], 'change': []})
        self.linear.delete()
        brief = self.spec()['agent']['instructions']
        self.assertIn('Sentry (Read only)', brief)
        self.assertNotIn('Linear', brief)


class TurnTests(SourcesCase):
    def test_every_source_offers_the_group_and_the_brief_names_them(self):
        spec = self.spec()
        self.assertIn('sources', spec['varic_tools'])
        brief = spec['agent']['instructions']
        self.assertIn('Sentry (Read only)', brief)
        self.assertIn('source_change', brief)
        self.assertNotIn('sources', spec['agent'])
        self.assertEqual(self.dialled, [], 'a turn is briefed without dialling anything')

    def test_none_ticked_offers_no_group_and_says_nothing(self):
        self.patch({'ids': [], 'change': []})
        spec = self.spec()
        self.assertNotIn('sources', spec['varic_tools'])
        self.assertNotIn('Sentry', spec['agent']['instructions'])
        self.assertNotIn('## Your sources', spec['agent']['instructions'])

    def test_a_review_turn_gets_no_group(self):
        self.turn()
        AgentTurn.objects.filter(agent_id=self.agent['id']).update(
            settings={'review': True, 'tools': ['read'], 'approvals': 'all'}
        )
        work = self.claim()
        spec = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box)).json()
        self.assertEqual(spec['varic_tools'], ['memory'])

    def test_an_expired_sign_in_is_named_in_the_brief_and_the_answer(self):
        self.sentry.public_config = {
            **self.sentry.public_config,
            'auth': 'oauth',
            'grant_expired': True,
        }
        self.sentry.save()
        brief = self.spec()['agent']['instructions']
        self.assertIn('Sentry: the sign-in expired', brief)
        answer = self.call(
            'source_call', source='Sentry', tool='search_issues', args={'query': 'x'}
        )
        self.assertIn('Sentry can’t be asked: the sign-in expired', answer['error'])
        self.assertIn('Sentry — can’t be asked', self.call('sources')['text'])
        self.assertEqual(self.dialled, [])


class ToolTests(SourcesCase):
    def setUp(self):
        super().setUp()
        self.patch({'ids': None, 'change': [self.linear.id]})
        self.spec()

    def test_sources_answers_without_dialling_or_renewing(self):
        renewed = self.renewing()
        text = self.call('sources')['text']
        self.assertIn('Sentry (Read only)', text)
        self.assertIn('Linear (Read and write)', text)
        self.assertEqual((self.dialled, [s for s in renewed if s]), ([], []))

    def renewing(self):
        """The selections `fresh` is asked to renew; `set()` renews none."""
        from agentbuilder.mcp_oauth import refresh

        real, renewed = refresh.fresh, []

        def fresh(rows, selected=None, **kw):
            renewed.append(selected)
            return real(rows, selected, **kw)

        p = mock.patch.object(refresh, 'fresh', fresh)
        p.start()
        self.addCleanup(p.stop)
        return renewed

    def test_a_call_dials_and_renews_only_the_named_source(self):
        renewed = self.renewing()
        got = self.call(
            'source_call', source='Sentry', tool='search_issues', args={'query': 'boom'}
        )
        self.assertIn("Sentry search_issues {'query': 'boom'}", got['text'])
        self.assertEqual(
            (self.dialled, [s for s in renewed if s]), (['Sentry'], [{str(self.sentry.id)}])
        )
        self.assertEqual(self.servers['Linear'].calls, [])

    def test_read_only_runs_only_what_is_marked_read_only_and_names_the_rest(self):
        text = self.call('source_tools', source='Sentry')['text']
        self.assertIn('search_issues(query: string) — Find issues', text)
        self.assertIn('Held back, because Sentry is Read only for you and they may change things: '
                      'update_issue, tag_issue.', text)  # fmt: skip
        for tool in ('update_issue', 'tag_issue'):
            got = self.call('source_call', source='Sentry', tool=tool, args={})
            self.assertIn('Sentry is Read only for you', got['error'])
        self.assertEqual(self.servers['Sentry'].calls, [])
        self.assertEqual(self.dialled, ['Sentry'], 'once listed, a refusal needs no dial')

    def test_read_and_write_set_mid_turn_takes_effect_without_a_re_list(self):
        self.call('source_tools', source='Sentry')
        self.patch({'ids': None, 'change': [self.linear.id, self.sentry.id]})
        done = self.call('source_change', source='Sentry', tool='update_issue', args={'id': 3})
        self.assertIn('Sentry update_issue', done['text'])
        self.assertEqual(self.servers['Sentry'].calls, [('update_issue', {'id': 3})])

    def test_a_write_the_server_declares_does_not_run_on_read_only(self):
        self.servers['Sentry']._tools.append(
            {'name': 'create_issue', 'description': 'Open an issue', 'input_schema': {},
             'annotations': {'readOnlyHint': False, 'destructiveHint': False}}
        )  # fmt: skip
        got = self.call('source_call', source='Sentry', tool='create_issue', args={'t': 'x'})
        self.assertIn('Sentry is Read only for you', got['error'])
        self.assertEqual(self.servers['Sentry'].calls, [])

    def test_a_tool_it_does_not_have_is_named_with_the_ones_it_has(self):
        got = self.call('source_call', source='Sentry', tool='nope', args={})
        self.assertEqual(
            got['error'], 'nope is not a tool of Sentry. Its tools are: search_issues.'
        )

    def test_a_source_that_marks_nothing_read_only_says_so(self):
        for t in self.servers['Sentry']._tools:
            t.pop('annotations', None)
        text = self.call('source_tools', source='Sentry')['text']
        self.assertIn('Sentry does not say which of its tools only read', text)

    def test_read_and_write_lists_all_and_marks_what_may_change(self):
        text = self.call('source_tools', source='Linear')['text']
        self.assertIn(f'update_issue() — Change an issue — {agents_sources_call.CHANGES}', text)
        self.assertIn(f'tag_issue() — Tag an issue — {agents_sources_call.CHANGES}', text)
        self.assertIn('search_issues(query: string) — Find issues\n', text)
        self.assertNotIn('Held back', text)

    def test_a_change_goes_only_through_source_change_on_read_and_write(self):
        through_call = self.call('source_call', source='Linear', tool='tag_issue', args={})
        self.assertIn('use source_change; it asks the person first', through_call['error'])
        on_read_only = self.call('source_change', source='Sentry', tool='update_issue', args={})
        self.assertIn('Sentry is Read only for you', on_read_only['error'])
        done = self.call('source_change', source='Linear', tool='update_issue', args={'id': 7})
        self.assertIn('Linear update_issue', done['text'])
        self.assertEqual(self.servers['Linear'].calls, [('update_issue', {'id': 7})])
        self.assertEqual(self.servers['Sentry'].calls, [])

    def test_string_args_are_read_and_anything_else_is_refused(self):
        self.call('source_change', source='Linear', tool='update_issue', args='{"id": 8}')
        self.assertEqual(self.servers['Linear'].calls, [('update_issue', {'id': 8})])
        for bad in ('not json', '[1]', 5):
            got = self.call('source_change', source='Linear', tool='update_issue', args=bad)
            self.assertEqual(got['error'], 'args must be an object (a JSON object).')
        self.assertEqual(len(self.servers['Linear'].calls), 1)
