"""Run (desktop profile): SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh
devtools.tests.test_agents_templates"""

import os
from unittest import mock

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import SimpleTestCase, tag

from agents_core.templates import CHANNELS, TEMPLATES, SlackChannel, materialize
from devtools import agents, agents_memory, agents_templates, agents_triggers
from devtools.factories import mkproject, vendor_model
from devtools.models import Agent, AgentTrigger
from devtools.tests.test_cloud_agents import AgentCase
from devtools.utility_llm import NO_AI, TIER_PREFIX

CHANNEL = {'id': 'C1', 'name': 'general'}
SLACK = mock.patch('devtools.agents_slack.connection', return_value=object())
TEAMS = mock.patch('devtools.agents_teams.connection', return_value=object())
HERE = mock.patch('devtools.local_box.on_this_computer', return_value=True)
GITHUB = mock.patch.multiple(
    'devtools.agents_github', token=lambda ctx: 'ghp_x', repo=lambda p: 'o/r'
)


def stub(t):
    return {
        i.key: SlackChannel('C1', 'general')
        if i.kind == 'slack_channel'
        else SlackChannel('*', '')
        if i.kind in CHANNELS
        else i.default or 'x'
        for i in t.inputs
    }


@tag('desktop')
class ContractTests(SimpleTestCase):
    def test_every_template_materializes_into_what_the_agent_and_trigger_validators_accept(self):
        for t in TEMPLATES.values():
            with self.subTest(template=t.key):
                made = materialize(t, stub(t), 'Asia/Kolkata')
                agents.validate(made.agent)
                for body in made.triggers:
                    agents_triggers.validate({**body, 'agent_id': 1})
                for path, text in made.memory.items():
                    self.assertRegex(path, agents_memory.PATH)
                    if path.endswith('/SKILL.md'):
                        self.assertLessEqual(
                            {'name', 'description'}, agents_memory._front(text).keys()
                        )

    def test_no_template_names_a_vendor_its_model_is_the_project_model_or_a_tier(self):
        for t in TEMPLATES.values():
            with self.subTest(template=t.key):
                self.assertNotIn('provider', t.agent)
                model = t.agent.get('model', '')
                self.assertTrue(not model or model.startswith(TIER_PREFIX), model)


@tag('desktop')
class TemplateApiTests(AgentCase):
    def setUp(self):
        super().setUp()
        hosted = mock.patch('devtools.local_box.on_this_computer', return_value=False)
        hosted.start()
        self.addCleanup(hosted.stop)
        self.project.model = vendor_model('openai')
        self.project.save(update_fields=['model'])
        cred = self.project.credential
        cred.extra_provider_keys = {**cred.extra_provider_keys, 'openai': 'sk-project-openai'}
        cred.save()

    def workspace_ai(self):
        """With no project an agent runs on the workspace's chosen AI (`agents_login.pick`)."""
        ws = self.project.workspace
        ws.model = vendor_model('openai')
        ws.save(update_fields=['model'])

    def get_catalog(self, **kw):
        r = self.client.get(
            f'/api/agents/templates/?project_id={kw.get("project", self.project.id)}'
        )
        return r

    def missing(self):
        r = self.get_catalog()
        self.assertEqual(r.status_code, 200, r.content)
        return {t['key']: t['missing'] for t in r.json()}

    def make(self, key, inputs=None, **extra):
        body = {'project_id': self.project.id, 'key': key, 'inputs': inputs or {}, **extra}
        return self.post('/api/agents/from-template/', body)

    def test_the_catalog_lists_the_roster_in_order_with_what_the_project_lacks(self):
        with GITHUB:
            r = self.get_catalog()
        self.assertEqual([t['key'] for t in r.json()], list(TEMPLATES))
        with GITHUB:
            self.assertEqual(self.missing(), {'slack-helper': ['slack'], 'teams-helper': ['teams'],
                                              'release-notes': [], 'pr-reviewer': []})  # fmt: skip
        with SLACK, mock.patch('devtools.agents_github.token', return_value=''):
            self.assertEqual(self.missing(), {'slack-helper': [], 'teams-helper': ['teams'],
                                              'release-notes': ['github'], 'pr-reviewer': ['github']})  # fmt: skip
        with TEAMS, GITHUB:
            self.assertEqual(self.missing()['slack-helper'], ['slack'], 'Teams is not Slack')
            self.assertEqual(self.missing()['teams-helper'], [])
        no_repo = mock.patch.multiple('devtools.agents_github', token=lambda ctx: 'ghp_x',
                                      repo=lambda p: '')  # fmt: skip
        with SLACK, no_repo:  # connected: the agent picks its repos itself
            self.assertEqual(self.missing()['pr-reviewer'], [])
            self.assertEqual(self.make('pr-reviewer').json()['detail'],
                             agents_templates.NO_REPOS)  # fmt: skip
        self.project.credential.delete()
        with SLACK, TEAMS, GITHUB:
            self.assertEqual(set(map(tuple, self.missing().values())), {('provider',)})

    def test_a_login_the_project_model_does_not_run_on_is_no_provider(self):
        cred = self.project.credential
        cred.extra_provider_keys = {'openrouter': 'sk-or-test'}
        cred.save()
        with SLACK, TEAMS, GITHUB:
            self.assertEqual(set(map(tuple, self.missing().values())), {('provider',)})
            r = self.make('slack-helper', {'channel': CHANNEL})
        self.assertEqual((r.status_code, r.json()['missing']), (409, ['provider']))

    def test_no_ai_chosen_refuses_with_the_one_no_ai_sentence(self):
        self.project.model = ''
        self.project.save(update_fields=['model'])
        with SLACK, TEAMS, GITHUB:
            self.assertEqual(set(map(tuple, self.missing().values())), {('provider',)})
            r = self.make('slack-helper', {'channel': CHANNEL})
        self.assertEqual(
            (r.status_code, r.json()), (409, {'detail': NO_AI, 'missing': ['provider']})
        )
        self.assertEqual(Agent.objects.count(), 1)

    def test_only_a_template_with_setup_steps_sends_them(self):
        with GITHUB:
            setup = {t['key']: t['setup'] for t in self.get_catalog().json()}
        self.assertIn('Pull requests', setup['pr-reviewer'])
        self.assertEqual(
            {setup[k] for k in ('slack-helper', 'teams-helper', 'release-notes')}, {''}
        )

    def test_the_catalog_of_a_project_the_user_cannot_see_is_a_404(self):
        other = mkproject(name='Q', owner=User.objects.create_user('o', 'o@t.com', 'pw'))
        self.assertEqual(self.get_catalog(project=other.id).status_code, 404)
        self.assertEqual(self.make('slack-helper', project_id=other.id).status_code, 404)

    def test_a_slack_template_makes_the_agent_its_mention_trigger_and_remembers_where_it_came_from(
        self,
    ):
        with SLACK:
            r = self.make('slack-helper', {'channel': CHANNEL})
        self.assertEqual(r.status_code, 201, r.content)
        out = r.json()
        self.assertEqual((out['agent']['name'], out['agent']['template'], out['agent']['template_version']),
                         ('Slack helper', 'slack-helper', 2))  # fmt: skip
        self.assertEqual(out['agent']['tools'], ['read', 'ls', 'grep', 'find'])
        self.assertEqual(
            out['triggers'][0]['config'], {'channel_id': 'C1', 'channel_name': 'general'}
        )
        self.assertEqual(AgentTrigger.objects.get().agent_id, out['agent']['id'])
        self.assertNotIn('url', out['triggers'][0])

    def test_the_teams_helper_listens_anywhere_in_teams(self):
        with TEAMS:
            r = self.make('teams-helper', {'channel': {'id': '*', 'name': ''}})
        self.assertEqual(r.status_code, 201, r.content)
        out = r.json()
        self.assertEqual((out['agent']['name'], out['agent']['tools']),
                         ('Teams helper', ['read', 'ls', 'grep', 'find']))  # fmt: skip
        self.assertEqual(
            out['triggers'][0]['config'], {'channel_id': '*', 'channel_name': '', 'app': 'teams'}
        )

    def test_on_this_computer_no_teams_template_is_listed_or_made(self):
        with HERE, TEAMS, GITHUB:
            self.assertNotIn('teams-helper', self.missing())
            self.assertIn('slack-helper', self.missing())
            self.assertEqual(
                self.make('teams-helper', {'channel': {'id': '*', 'name': ''}}).status_code, 404
            )

    def test_a_schedule_template_carries_its_skill_and_the_callers_zone(self):
        with GITHUB:
            r = self.make('release-notes', {'time': '08:30'}, tz='Asia/Kolkata')
        self.assertEqual(r.status_code, 201, r.content)
        agent = Agent.objects.get(pk=r.json()['agent']['id'])
        self.assertIn('skills/release-notes/SKILL.md', agent.memory)
        trigger = AgentTrigger.objects.get(agent=agent)
        self.assertEqual((trigger.config['tz'], trigger.config['time']), ('Asia/Kolkata', '08:30'))
        self.assertIsNotNone(trigger.next_fire_at)

    def test_a_webhook_template_returns_its_url_once(self):
        with GITHUB:
            made = self.make('pr-reviewer').json()
        url = made['triggers'][0]['url']
        self.assertIn('/api/agents/hooks/', url)
        listed = self.client.get('/api/agents/triggers/').json()
        self.assertNotIn('url', [t for t in listed if t['id'] == made['triggers'][0]['id']][0])

    def test_the_pr_reviewer_starts_a_turn_only_for_a_pull_request_that_opens(self):
        with GITHUB:
            made = self.make('pr-reviewer').json()
        path = '/' + made['triggers'][0]['url'].split('://', 1)[1].split('/', 1)[1]
        self.client.logout()  # GitHub is another app
        pr = {'number': 7, 'pull_request': {'title': 'T', 'html_url': 'u'}}
        started = mock.Mock(turn=mock.Mock(id=1))
        with mock.patch.object(agents_triggers, '_hook', return_value=started) as fire:
            for body in ({'zen': 'Keep it logically awesome.'}, {**pr, 'action': 'labeled'},
                         {**pr, 'action': 'synchronize'}):  # fmt: skip
                with self.subTest(body=body):
                    r = self.post(path, body)
                    self.assertEqual(r.status_code, 200, r.content)
                    self.assertIn('skipped', r.json())
            fire.assert_not_called()
            self.assertEqual(self.post(path, {**pr, 'action': 'opened'}).status_code, 202)
            self.assertEqual(fire.call_count, 1)

    def test_saving_the_pr_reviewer_trigger_from_its_form_keeps_its_filter(self):
        with GITHUB:
            made = self.make('pr-reviewer').json()
        trigger = made['triggers'][0]
        path = '/' + trigger['url'].split('://', 1)[1].split('/', 1)[1]
        r = self.client.patch(f"/api/agents/triggers/{trigger['id']}/", {'config': {'prompt': 'Review it.'}},
                              content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.client.logout()
        pr = {'number': 7, 'pull_request': {'title': 'T', 'html_url': 'u'}, 'action': 'closed'}
        with mock.patch.object(agents_triggers, 'fire') as fire:
            self.assertIn('skipped', self.post(path, pr).json())
        fire.assert_not_called()

    def test_a_webhook_filter_is_checked_when_the_trigger_is_saved(self):
        for only in ({'action': 'opened'}, {'action': []}, {'action': [1]}, {'': ['a']}, ['a']):
            with self.subTest(only=only):
                r = self.post('/api/agents/triggers/', {'agent_id': self.agent['id'], 'kind': 'webhook',
                                                        'config': {'only': only}})  # fmt: skip
                self.assertEqual(r.status_code, 400, r.content)

    def test_a_missing_need_is_a_409_that_names_it_and_makes_nothing(self):
        r = self.make('slack-helper', {'channel': CHANNEL})
        self.assertEqual(
            (r.status_code, r.json()),
            (409, {'detail': 'Connect Slack first.', 'missing': ['slack']}),
        )
        self.assertEqual(Agent.objects.count(), 1)

    def test_a_bad_input_is_a_400_naming_it_and_an_unknown_key_a_404(self):
        with SLACK:
            r = self.make('slack-helper', {'channel': {'id': '', 'name': ''}})
        self.assertEqual(r.status_code, 400)
        self.assertIn('channel', r.json()['detail'])
        self.assertEqual(self.make('nope').status_code, 404)
        self.assertEqual(Agent.objects.count(), 1)

    def test_a_name_that_is_taken_gets_a_number_unless_the_caller_chose_one(self):
        with SLACK:
            names = [
                self.make('slack-helper', {'channel': CHANNEL}).json()['agent']['name']
                for _ in range(3)
            ]
            clash = self.make('slack-helper', {'channel': CHANNEL}, name='slack helper')
            chosen = self.make('slack-helper', {'channel': CHANNEL}, name='Mine')
        self.assertEqual(names, ['Slack helper', 'Slack helper 2', 'Slack helper 3'])
        self.assertEqual(clash.status_code, 400)
        self.assertEqual(chosen.json()['agent']['name'], 'Mine')

    def test_with_no_project_the_agent_is_the_workspaces_and_github_needs_no_project(self):
        self.workspace_ai()
        provider = mock.patch('devtools.agents_login.available', return_value=[{'id': 'openai'}])
        with GITHUB, SLACK, TEAMS, provider:
            r = self.client.get('/api/agents/templates/')
            self.assertEqual({t['key']: t['missing'] for t in r.json()},
                             {'slack-helper': [], 'teams-helper': [], 'release-notes': [], 'pr-reviewer': []})  # fmt: skip
            made = self.post('/api/agents/from-template/',
                             {'key': 'slack-helper', 'inputs': {'channel': CHANNEL}})  # fmt: skip
        self.assertEqual(made.status_code, 201, made.content)
        agent = made.json()['agent']
        # R636: the one login here, stored -- never '' left to a default the sheet never showed.
        self.assertEqual((agent['workspace_id'], agent['project_id'], agent['provider']),
                         (self.project.workspace_id, None, 'openai'))  # fmt: skip

    def test_a_free_name_counts_every_agent_of_the_workspace(self):
        self.workspace_ai()
        provider = mock.patch('devtools.agents_login.available', return_value=[{'id': 'openai'}])
        with SLACK, provider:
            first = self.post('/api/agents/from-template/',
                              {'key': 'slack-helper', 'inputs': {'channel': CHANNEL}})  # fmt: skip
            second = self.make('slack-helper', {'channel': CHANNEL})
        self.assertEqual((first.json()['agent']['name'], second.json()['agent']['name']),
                         ('Slack helper', 'Slack helper 2'))  # fmt: skip

    def test_a_trigger_that_fails_leaves_no_agent(self):
        before = Agent.objects.count()
        with GITHUB, mock.patch('devtools.agents_triggers.create', side_effect=ValueError('no')):
            r = self.make('pr-reviewer')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Agent.objects.count(), before)

    def test_a_hand_made_agent_has_no_template(self):
        self.assertEqual((self.agent['template'], self.agent['template_version']), ('', None))


SERVER = {'base_url': 'https://model1.example', 'checks': {'v': 2, 'models': {
    'qwen': {'verdict': 'ready'}, 'llama': {'verdict': 'not_ready'}}}}  # fmt: skip


@tag('desktop')
class TemplateAiTests(AgentCase):
    """With no AI chosen, a template's agent runs on the only login here, as New agent picks
    it -- on the user's own server, a model that passed Test server."""

    def catalog(self, logins, server=None):
        with SLACK, GITHUB, self.logins(logins, server):
            return {t['key']: t for t in self.client.get('/api/agents/templates/').json()}

    def logins(self, ids, server=None):
        return mock.patch.multiple(
            'devtools.agents_login',
            available=lambda ctx: [{'id': i} for i in ids],
            _server=lambda ctx, model='': server or {},
            _servers=lambda ctx: [server] if server else [],
        )

    def make(self, logins, server=None):
        with SLACK, self.logins(logins, server):
            return self.post('/api/agents/from-template/',
                             {'key': 'slack-helper', 'inputs': {'channel': CHANNEL}})  # fmt: skip

    def test_a_connected_tested_server_is_the_ai_and_the_agent_runs_on_its_tested_model(self):
        t = self.catalog(['endpoint'], SERVER)['slack-helper']
        self.assertEqual((t['missing'], t['provider_gap']), ([], ''))
        r = self.make(['endpoint'], SERVER)
        self.assertEqual(r.status_code, 201, r.content)
        agent = r.json()['agent']
        self.assertEqual((agent['provider'], agent['model']), ('endpoint', 'qwen'))

    def test_a_server_with_no_model_past_test_server_says_so(self):
        untested = {'base_url': 'https://model1.example'}
        t = self.catalog(['endpoint'], untested)['slack-helper']
        self.assertEqual((t['missing'], t['provider_gap']), (['provider'], 'untested'))
        r = self.make(['endpoint'], untested)
        self.assertEqual(
            (r.status_code, r.json()['detail']), (409, agents_templates.GAPS['untested'])
        )
        self.assertIn('Test server', agents_templates.GAPS['untested'])

    def test_with_no_login_a_projectless_agent_is_not_told_about_a_project(self):
        t = self.catalog([])['slack-helper']
        self.assertEqual((t['missing'], t['provider_gap']), (['provider'], 'none'))
        detail = self.make([]).json()['detail']
        self.assertEqual(detail, 'Agents need an AI. Connect one, or test your own server.')
        self.assertNotIn('project', detail)

    def test_several_logins_and_none_chosen_asks_for_a_choice_not_a_vendor_by_order(self):
        t = self.catalog(['anthropic', 'openai'])['slack-helper']
        self.assertEqual((t['missing'], t['provider_gap']), (['provider'], 'choose'))
        self.assertNotIn('project', self.make(['anthropic', 'openai']).json()['detail'])

    def test_one_vendor_login_and_none_chosen_runs_on_it(self):
        r = self.make(['openai'])
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['agent']['provider'], 'openai')

    def test_a_picked_login_and_model_is_what_the_agent_runs_on(self):
        with SLACK, self.logins(['anthropic', 'endpoint'], SERVER):
            body = {'key': 'slack-helper', 'inputs': {'channel': CHANNEL}, 'provider': 'endpoint'}
            picked = self.post('/api/agents/from-template/', {**body, 'model': 'qwen'})
            untested = self.post('/api/agents/from-template/', {**body, 'model': 'llama'})
            elsewhere = self.post('/api/agents/from-template/', {**body, 'provider': 'gemini'})
        self.assertEqual(picked.status_code, 201, picked.content)
        self.assertEqual((picked.json()['agent']['provider'], picked.json()['agent']['model']),
                         ('endpoint', 'qwen'))  # fmt: skip
        self.assertEqual((untested.status_code, untested.json()['detail']),
                         (409, agents_templates.GAPS['untested']))  # fmt: skip
        self.assertEqual((elsewhere.status_code, elsewhere.json()['missing']), (409, ['provider']))

    def test_a_picked_effort_is_what_the_agent_reasons_at_and_a_bad_one_is_a_400(self):
        with SLACK, self.logins(['anthropic', 'openai']):
            body = {'key': 'slack-helper', 'inputs': {'channel': CHANNEL}, 'provider': 'openai'}
            picked = self.post('/api/agents/from-template/', {**body, 'effort': 'high'})
            bad = self.post('/api/agents/from-template/', {**body, 'effort': 'huge'})
        self.assertEqual(picked.status_code, 201, picked.content)
        self.assertEqual(picked.json()['agent']['effort'], 'high')
        self.assertEqual(bad.status_code, 400, bad.content)

    def test_a_workspace_default_does_not_hide_the_choice_among_several_logins(self):
        """R636: the sheet shows no default, so several logins ask -- the agent never saves
        provider '' because a default was set somewhere the person cannot see."""
        with mock.patch('devtools.agents_templates.writer', return_value='claude-sonnet-5-5'):
            t = self.catalog(['anthropic', 'endpoint'], SERVER)['slack-helper']
            self.assertEqual((t['missing'], t['provider_gap']), (['provider'], 'choose'))
            refused = self.make(['anthropic', 'endpoint'], SERVER)
            with SLACK, self.logins(['anthropic', 'endpoint'], SERVER):
                body = {'key': 'slack-helper', 'inputs': {'channel': CHANNEL}}
                picked = self.post('/api/agents/from-template/', {**body, 'provider': 'anthropic'})
        self.assertEqual((refused.status_code, refused.json()['missing']), (409, ['provider']))
        self.assertEqual(picked.status_code, 201, picked.content)
        self.assertEqual(picked.json()['agent']['provider'], 'anthropic')
