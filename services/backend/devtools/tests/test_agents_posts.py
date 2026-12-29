"""An agent posts to Slack or Teams from any run: which tools a run gets, the channels it may post in
unasked, and what an "always" leaves.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_posts
"""

from types import SimpleNamespace
from unittest import mock

from devtools import agents_always, agents_posts, agents_slack_tools, agents_teams_tools
from devtools.models import Agent, AgentStep, AgentTurn
from devtools.tests.test_cloud_agents import _bearer
from devtools.tests.test_cloud_agents_slack import SlackCase
from devtools.tests.test_teams_auth import CHANNEL, TEAM, TeamsCase

ALERTS = {'app': 'slack', 'id': 'C1', 'name': 'alerts'}
OPS = '19:ops@thread.tacv2'


class Runs:
    """A run nobody started from a chat app, and the setting as the app saves it."""

    def agent_row(self):
        return Agent.objects.get(pk=self.agent['id'])

    def save_posts(self, *channels):
        url = f'/api/agents/{self.agent["id"]}/'
        return self.client.patch(
            url, data={'posts_to': list(channels)}, content_type='application/json'
        )

    def sent(self, prompt='Check the tables.'):
        self.post(f'/api/agents/{self.agent["id"]}/turns/', {'prompt': prompt})
        work = self.claim()
        r = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()


class SlackPostsTests(Runs, SlackCase):
    def setUp(self):
        super().setUp()
        self.joined = {'C1': 'alerts', 'C2': 'data-team'}
        self.api = []

        def request(method, url, **kw):
            name = url.rsplit('/', 1)[-1]
            self.api.append((name, kw.get('json') or kw.get('params') or {}))
            found = [{'id': i, 'name': n} for i, n in self.joined.items()]
            return mock.Mock(status_code=200, json=lambda: {'ok': True, 'channels': found})

        p = mock.patch('requests.request', side_effect=request)
        p.start()
        self.addCleanup(p.stop)

    def posted(self):
        return [(a['channel'], a['text']) for n, a in self.api if n == 'chat.postMessage']

    def run_post(self, **args):
        turn = AgentTurn.objects.latest('id')
        return agents_slack_tools.tool(turn, 'slack_post', {'text': 'Late.', **args})

    def test_a_run_started_in_the_app_may_post_and_is_told_where(self):
        self.assertEqual(self.save_posts({**ALERTS, 'name': 'a lie'}).status_code, 200)
        spec = self.sent()
        self.assertIn('slack_send', spec['varic_tools'])
        self.assertNotIn('slack', spec['varic_tools'])
        self.assertIn('without a go-ahead: #alerts in Slack', spec['agent']['instructions'])
        self.assertNotIn('posts_to', spec['agent'])
        patterns = [r['pattern'] for r in spec['agent']['rules']]
        self.assertEqual(patterns, ['slack: post C1', 'slack: post alerts'])

    def test_with_nothing_listed_it_can_still_ask(self):
        spec = self.sent()
        self.assertIn('slack_send', spec['varic_tools'])
        self.assertEqual(spec['agent']['rules'], [])
        self.assertNotIn('without a go-ahead', spec['agent']['instructions'])

    def test_no_slack_an_old_worker_or_a_scheduled_check_gets_no_post_tools(self):
        self.sent()
        turn = AgentTurn.objects.latest('id')
        on = lambda box=None: agents_posts.apps(turn, box, None)  # noqa: E731
        self.assertEqual(on(), ['slack'])
        old = SimpleNamespace(this_computer=False, agent_version='3.0.0')
        self.assertEqual(on(old), [])
        self.assertEqual(on(SimpleNamespace(this_computer=False, agent_version='3.0.1')), ['slack'])
        turn.origin = 'proactive'
        self.assertEqual(on(), [])
        turn.origin = ''
        self.conn.delete()
        self.assertEqual(on(), [])

    def test_a_run_from_a_slack_thread_keeps_its_tools_and_gets_the_list(self):
        self.save_posts(ALERTS)
        self.trigger('mention', channel_name='ops')
        self.mention()
        r = self.client.get(f'/api/devtools/host/work/{self.claim()}/agent/', **_bearer(self.box))
        spec = r.json()
        self.assertIn('slack', spec['varic_tools'])
        self.assertNotIn('slack_send', spec['varic_tools'])
        self.assertIn({'pattern': 'slack: post alerts', 'action': 'allow'}, spec['agent']['rules'])

    def test_it_posts_with_no_thread_to_name(self):
        self.sent()
        self.assertEqual(self.run_post(channel='#alerts'), 'Posted.')
        self.assertEqual(self.posted(), [('C1', 'Late.')])

    def test_it_never_posts_where_the_bot_is_not(self):
        self.sent()
        for channel in ('C999', 'D123', 'nowhere', ''):
            with self.assertRaises(ValueError, msg=channel):
                self.run_post(channel=channel)
        self.assertEqual(self.posted(), [])

    def test_a_listed_name_is_the_channel_that_was_picked_after_a_rename(self):
        self.save_posts(ALERTS)
        self.sent()
        self.joined = {'C1': 'alerts-old', 'C7': 'alerts'}
        self.run_post(channel='alerts')
        self.assertEqual(self.posted(), [('C1', 'Late.')])

    def test_everyone_is_never_pinged(self):
        self.sent()
        self.run_post(channel='alerts', text='<!channel> @here late')
        self.assertNotIn('<!channel>', self.posted()[0][1])
        self.assertNotIn('@here', self.posted()[0][1])

    def test_other_slack_tools_still_need_a_thread(self):
        self.sent()
        turn = AgentTurn.objects.latest('id')
        for name in ('slack_react', 'slack_watch'):
            with self.assertRaisesRegex(ValueError, 'no Slack thread'):
                agents_slack_tools.tool(turn, name, {'channel': 'alerts', 'job': 'x', 'emoji': 'x'})

    def test_only_a_channel_the_bot_is_in_is_saved(self):
        for bad in ({**ALERTS, 'id': 'C999'}, {**ALERTS, 'app': 'fax'}, 'alerts', {'app': 'slack'}):
            self.assertEqual(self.save_posts(bad).status_code, 400, bad)
        teams = {'app': 'teams', 'id': OPS, 'name': 'Ops'}
        self.assertEqual(self.save_posts(teams).status_code, 400)
        self.assertEqual(self.agent_row().posts_to, [])

    def test_a_saved_channel_stays_when_slack_is_gone_and_can_be_removed(self):
        self.save_posts(ALERTS)
        self.conn.delete()
        self.assertEqual(self.save_posts(ALERTS).status_code, 200)
        self.assertEqual(self.agent_row().posts_to, [ALERTS])
        self.save_posts()
        self.assertEqual(self.agent_row().posts_to, [])

    def always(self, channel, decision='allow'):
        self.sent()
        turn = AgentTurn.objects.latest('id')
        step = AgentStep.objects.create(turn=turn, seq=99, kind='approval', name='slack_post', payload={
            'id': 'a', 'text': f'slack: post {channel}\nLate.', 'kinds': [f'post:slack:{channel}']})  # fmt: skip
        inline = mock.patch('core.background.submit', side_effect=lambda task, *a: task(*a))
        with inline, self.captureOnCommitCallbacks(execute=True):
            agents_always.save(step, decision)

    def test_always_lists_the_channel_and_adds_no_rule(self):
        self.always('#data-team')
        self.assertEqual(self.agent_row().posts_to,
                         [{'app': 'slack', 'id': 'C2', 'name': 'data-team'}])  # fmt: skip
        self.assertEqual(self.agent_row().rules, [])

    def test_always_for_a_channel_the_bot_is_not_in_lists_nothing(self):
        self.always('#nowhere')
        self.assertEqual(self.agent_row().posts_to, [])


class TeamsPostsTests(Runs, TeamsCase):
    def setUp(self):
        super().setUp()
        self.conn.public_config = {
            **self.conn.public_config,
            'teams': [{'id': TEAM, 'name': 'Eng'}],
        }
        self.conn.save()
        self.answers['/conversations'] = {'conversations': [
            {'id': TEAM, 'name': None}, {'id': CHANNEL, 'name': 'Chan'}, {'id': OPS, 'name': 'Ops'}]}  # fmt: skip

    def test_a_run_nobody_started_in_teams_posts_there(self):
        r = self.save_posts({'app': 'teams', 'id': OPS, 'name': 'x'})
        self.assertEqual(r.json()['posts_to'], [{'app': 'teams', 'id': OPS, 'name': 'Eng › Ops'}])
        spec = self.sent()
        self.assertIn('teams_send', spec['varic_tools'])
        patterns = [r['pattern'] for r in spec['agent']['rules']]
        self.assertEqual(
            patterns, [f'teams: post {OPS}', 'teams: post eng › ops', 'teams: post ops']
        )
        self.calls.clear()
        turn = AgentTurn.objects.latest('id')
        said = agents_teams_tools.tool(turn, 'teams_post', {'text': 'Late.', 'channel': 'ops'})
        self.assertEqual(said, 'Posted.')
        ((_, _, body),) = [c for c in self.calls if c[0] == 'POST']
        self.assertEqual(body['channelData'], {'channel': {'id': OPS}})
        self.assertEqual(body['activity']['text'], 'Late.')
        with self.assertRaisesRegex(ValueError, 'Supply a Teams channel'):
            agents_teams_tools.tool(turn, 'teams_post', {'text': 'Late.'})

    def post_tagging(self, text):
        people = {'members': [{'aadObjectId': 'a1', 'name': 'Ana Silva', 'email': 'ana@contoso.com'},
                              {'aadObjectId': 'r1', 'name': 'Raj & Co', 'email': ''}]}  # fmt: skip
        self.answers = {'pagedmembers': people, **self.answers}
        self.sent()
        self.calls.clear()
        turn = AgentTurn.objects.latest('id')
        return agents_teams_tools.tool(turn, 'teams_post', {'text': text, 'channel': 'ops'})

    def test_everyone_tagged_in_a_teams_post_is_notified(self):
        self.assertEqual(self.post_tagging('<@a1> <@r1> Late. <@a1>'), 'Posted.')
        ((_, _, body),) = [c for c in self.calls if c[0] == 'POST']
        ana, raj = '<at>Ana Silva</at>', '<at>Raj &amp; Co</at>'
        self.assertEqual(body['activity']['text'], f'{ana} {raj} Late. {ana}')
        self.assertEqual(body['activity']['entities'], [
            {'type': 'mention', 'text': ana, 'mentioned': {'id': 'a1', 'name': 'Ana Silva'}},
            {'type': 'mention', 'text': raj, 'mentioned': {'id': 'r1', 'name': 'Raj & Co'}}])  # fmt: skip

    def test_a_tag_for_someone_outside_the_team_is_not_posted(self):
        with self.assertRaisesRegex(ValueError, 'Not posted: nobody there is <@zz>'):
            self.post_tagging('<@zz> Late.')
        self.assertFalse([c for c in self.calls if c[0] == 'POST'])

    def test_a_bare_name_two_teams_share_is_not_listed(self):
        agent = Agent(posts_to=[{'app': 'teams', 'id': 'a', 'name': 'Eng › Ops'},
                                {'app': 'teams', 'id': 'b', 'name': 'Web › Ops'}])  # fmt: skip
        self.assertEqual(agents_posts.listed(agent, 'teams', 'Ops'), '')
        self.assertEqual(agents_posts.listed(agent, 'teams', 'web › ops'), 'b')
