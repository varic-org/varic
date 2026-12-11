"""What runs is not what is viewed: every hosted workspace the person is signed in to on this
computer runs its agents -- schedules, webhooks, Slack mentions -- while another is active,
each on its OWN keys and team pass. The page still lists the active one's alone. Removed from
a workspace (or signed out of it), its agents stop, saying why. One Slack team is one
workspace's, here too.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_workspace_isolation_2
"""

from datetime import timedelta
from unittest import mock, skipUnless

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from agentbuilder.models import Connection

from .. import agents_inbox, agents_socket, agents_triggers, team_link
from ..factories import workspace_for
from ..models import Agent, AgentTrigger, AgentTurn, WorkerHost, WorkspaceCredential
from .test_cloud_workspace_tag import TOKEN

ACME, BETA = {'id': 7, 'name': 'Acme'}, {'id': 8, 'name': 'Beta'}
PUSH = '/api/devtools/host/team-pass/'


def a_pass(ws, token):
    return {'token': token, 'prefix': token[:8], 'vendors': ['openai'],
            'base_urls': {'openai': f'https://varic.test/llm/{ws["id"]}/openai/v1'},
            'expires_at': (timezone.now() + timedelta(hours=12)).isoformat(),
            'spend_cap_usd': 25.0, 'workspace': ws}  # fmt: skip


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class EverySignedInWorkspaceRuns(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)
        self.passes = {}
        self.signed_in(ACME, BETA)
        self.bot = Agent.objects.create(workspace=self.ws, name='Acme bot', provider='openai')

    def signed_in(self, active, *others):
        """The app's push: `active` viewed, `others` signed in beside it."""
        link = lambda ws: {'workspace': ws, 'pass': self.passes.get(ws['id']),
                           'reason': '' if ws['id'] in self.passes else 'offline'}  # fmt: skip
        res = self.client_class().post(PUSH, {**link(active), 'others': [link(o) for o in others]},
                                       content_type='application/json',
                                       HTTP_X_VARIC_HOST_TOKEN=TOKEN)  # fmt: skip
        self.assertEqual(res.status_code, 200, res.content)

    def keys(self, ws, key):
        """A just-me OpenAI key of `ws`, saved while it is viewed."""
        self.signed_in(ws, *[o for o in (ACME, BETA) if o != ws])
        row = WorkspaceCredential.of(self.ws, create=True)
        row.extra_provider_keys = {'openai': key}
        row.save()

    def login(self, turn):
        """What the box on this computer is handed to run `turn`."""
        r = self.client_class().post('/api/devtools/host/local-box/', HTTP_X_VARIC_HOST_TOKEN=TOKEN)
        bearer = {row['box_id']: row['token'] for row in r.json()}
        WorkerHost.objects.filter(this_computer=True).update(last_seen_at=timezone.now())
        box = turn.work.pinned_to_id
        r = self.client_class().get('/api/devtools/host/next-work/?kinds=agents&protocol=2'
                                    '&caps=projectless', HTTP_AUTHORIZATION=f'Bearer {bearer[box]}')  # fmt: skip
        self.assertEqual(r.json()['work_id'], turn.work_id, r.content)
        spec = self.client_class().get(f'/api/devtools/host/work/{turn.work_id}/agent/',
                                       HTTP_AUTHORIZATION=f'Bearer {bearer[box]}')  # fmt: skip
        self.assertEqual(spec.status_code, 200, spec.content)
        return spec.json()['login']

    def start(self, text):
        bot = Agent.objects.get(pk=self.bot.pk)
        return agents_inbox.post(agents_inbox.Source.APP, agent=bot, text=text).turn

    def live_box(self):
        self.client_class().post('/api/devtools/host/local-box/', HTTP_X_VARIC_HOST_TOKEN=TOKEN)
        WorkerHost.objects.filter(this_computer=True).update(last_seen_at=timezone.now())

    def test_an_acme_schedule_fires_while_beta_is_viewed_and_spends_acmes_key(self):
        self.keys(ACME, 'sk-acme')
        self.keys(BETA, 'sk-beta')  # Beta viewed from here on
        self.live_box()
        AgentTrigger.objects.create(agent=self.bot, kind='schedule', enabled=True,
                                    config={'cron': '0 9 * * *'}, next_fire_at=timezone.now())  # fmt: skip
        self.assertEqual(agents_triggers.tick(), 1)
        turn = AgentTurn.objects.get(agent=self.bot)
        self.assertEqual(self.login(turn), {'provider': 'openai', 'key': 'sk-acme'})
        # Viewing is still Beta's alone.
        self.assertNotIn(self.bot.id, [a['id'] for a in self.client.get('/api/agents/').json()])
        self.assertEqual(self.client.get(f'/api/agents/{self.bot.id}/').status_code, 404)

    def test_an_acme_webhook_fires_while_beta_is_viewed(self):
        self.keys(ACME, 'sk-acme')
        self.keys(BETA, 'sk-beta')
        self.live_box()
        hook = AgentTrigger.objects.create(agent=self.bot, kind='webhook', enabled=True,
                                           config={'prompt': 'Deployed: {{ref}}'})  # fmt: skip
        token = agents_triggers.new_url(hook)['url'].rstrip('/').rsplit('/', 1)[1]
        status, answer = agents_triggers.receive(hook.id, token, '{"ref": "v1"}')
        self.assertEqual(status, 202, answer)
        turn = AgentTurn.objects.get(pk=answer['turn_id'])
        self.assertEqual(self.login(turn), {'provider': 'openai', 'key': 'sk-acme'})

    def test_an_acme_slack_mention_is_answered_while_beta_is_viewed(self):
        from ..tasks import agent_slack_mention

        self.keys(ACME, 'sk-acme')
        Connection.objects.create(
            owner=self.user, workspace=self.ws, integration='slack', name='Slack',
            public_config={'team_id': 'T1', 'bot_user_id': 'UBOT', 'channels': ['*']},
            secret_config={'bot_token': 'xoxb-acme', 'app_token': 'xapp-acme'},
        )  # fmt: skip
        AgentTrigger.objects.create(agent=self.bot, kind='mention', enabled=True,
                                    config={'channel_id': 'C9'})  # fmt: skip
        self.keys(BETA, 'sk-beta')
        self.live_box()
        self.assertEqual({c.cloud_workspace_id for c in agents_socket._rows()}, {7})
        with (
            mock.patch('agentbuilder.slack.SlackClient') as slack,
            mock.patch('devtools.agents_slack._name', lambda conn, uid, names: 'Ann'),
        ):
            slack.return_value.token = 'xoxb-acme'
            agent_slack_mention({'team_id': 'T1', 'channel': 'C9', 'ts': '1.0',
                                 'thread_ts': '1.0', 'user': 'U1', 'text': '<@UBOT> hi'})  # fmt: skip
        turn = AgentTurn.objects.get(agent=self.bot)
        self.assertEqual(self.login(turn), {'provider': 'openai', 'key': 'sk-acme'})

    def test_a_team_key_agent_of_acme_spends_acmes_pass_while_beta_is_viewed(self):
        self.passes = {
            7: a_pass(ACME, 'vmp_acme_' + 'a' * 40),
            8: a_pass(BETA, 'vmp_beta_' + 'b' * 40),
        }
        self.signed_in(BETA, ACME)
        self.live_box()
        turn = self.start('hi')
        self.assertEqual(self.login(turn), {'provider': 'openai', 'key': self.passes[7]['token'],
                                            'base_url': 'https://varic.test/llm/7/openai/v1'})  # fmt: skip

    def test_removed_from_acme_its_agents_stop_and_say_why(self):
        self.keys(ACME, 'sk-acme')
        self.live_box()
        turn = self.start('hi')
        due = AgentTrigger.objects.create(agent=self.bot, kind='schedule', enabled=True,
                                          config={'cron': '0 9 * * *'}, next_fire_at=timezone.now())  # fmt: skip
        self.signed_in(BETA)  # Acme no longer among the person's workspaces
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'failed')
        self.assertIn('Acme', turn.error)
        self.assertIn('no longer', turn.error)
        self.assertEqual(agents_triggers.tick(), 0)
        self.assertEqual(AgentTrigger.objects.get(pk=due.pk).next_fire_at, due.next_fire_at)
        with self.assertRaisesMessage(ValueError, 'does not run on this computer'):
            self.start('again')

    def test_not_a_member_any_more_stops_it_too(self):
        self.keys(ACME, 'sk-acme')
        self.live_box()
        turn = self.start('hi')
        res = self.client_class().post(PUSH, {'workspace': BETA, 'pass': None, 'reason': 'offline',
                                              'others': [{'workspace': ACME, 'pass': None,
                                                          'reason': 'not_member'}]},
                                       content_type='application/json', HTTP_X_VARIC_HOST_TOKEN=TOKEN)  # fmt: skip
        self.assertEqual(res.status_code, 200, res.content)
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'failed')
        self.assertIn('Acme', turn.error)

    def claim(self):
        r = self.client_class().post('/api/devtools/host/local-box/', HTTP_X_VARIC_HOST_TOKEN=TOKEN)
        WorkerHost.objects.filter(this_computer=True).update(last_seen_at=timezone.now())
        return [self.client_class().get('/api/devtools/host/next-work/?kinds=agents&protocol=2'
                                        '&caps=projectless', HTTP_AUTHORIZATION=f'Bearer {row["token"]}')
                for row in r.json()]  # fmt: skip

    def test_after_a_restart_a_workspace_left_meanwhile_runs_nothing(self):
        self.keys(ACME, 'sk-acme')
        self.live_box()
        turn = self.start('hi')
        team_link._links, team_link._active = {}, None  # the backend restarted: nothing held
        self.assertEqual({r.status_code for r in self.claim()}, {204})  # it waits for a push
        self.signed_in(BETA)  # the app's first push: Acme was left while the app was closed
        turn.refresh_from_db()
        self.assertEqual(turn.status, 'failed')
        self.assertIn('no longer', turn.error)
        self.assertEqual({r.status_code for r in self.claim()}, {204})

    def test_after_a_restart_a_workspace_still_signed_in_runs_on(self):
        self.keys(ACME, 'sk-acme')
        self.live_box()
        turn = self.start('hi')
        team_link._links, team_link._active = {}, None
        self.signed_in(BETA, ACME)
        claimed = [r.json()['work_id'] for r in self.claim() if r.status_code == 200]
        self.assertEqual(claimed, [turn.work_id])

    def test_signed_out_nothing_tagged_runs(self):
        AgentTrigger.objects.create(agent=self.bot, kind='schedule', enabled=True,
                                    config={'cron': '0 9 * * *'}, next_fire_at=timezone.now())  # fmt: skip
        team_link.forget()
        self.assertEqual(agents_triggers.tick(), 0)
        self.assertEqual(list(agents_socket._rows()), [])

    def test_a_pass_for_another_workspace_than_its_own_is_refused(self):
        res = self.client_class().post(PUSH, {'workspace': BETA, 'others': [
            {'workspace': ACME, 'pass': a_pass(BETA, 'vmp_' + 'x' * 40)}]},
            content_type='application/json', HTTP_X_VARIC_HOST_TOKEN=TOKEN)  # fmt: skip
        self.assertEqual(res.status_code, 400, res.content)


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only')
class OneSlackTeamOneWorkspace(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.ws = workspace_for(self.user)
        team_link.push(ACME, None, 'offline')
        Connection.objects.create(
            owner=self.user, workspace=self.ws, integration='slack', name='Slack',
            public_config={'team_id': 'T1', 'channels': ['*']},
            secret_config={'bot_token': 'xoxb-acme', 'app_token': 'xapp-acme'},
        )  # fmt: skip
        team_link.push(BETA, None, 'offline')  # Acme's row stays Acme's, whoever is signed in

    def test_the_paste_refuses_a_team_another_workspace_here_holds(self):
        who = {'team_id': 'T1', 'team': 'Acme Slack', 'user_id': 'UB'}
        with (
            mock.patch('agentbuilder.slack.SlackClient.display_name', return_value=''),
            mock.patch('agentbuilder.slack.SlackClient.auth_test') as auth_test,
        ):
            auth_test.return_value = who
            with self.assertRaisesMessage(
                ValueError, 'already connected to another Varic workspace'
            ):
                agents_socket.save(None, self.user, 'xoxb-beta', 'xapp-beta', workspace=self.ws)
        self.assertEqual(Connection.objects.filter(integration='slack').count(), 1)

    @override_settings(
        SLACK_CLIENT_ID='cid', SLACK_CLIENT_SECRET='csec',
        SLACK_OAUTH_REDIRECT_URI='https://x/cb/', SLACK_OAUTH_SUCCESS_URL='https://x/',
    )  # fmt: skip
    def test_add_to_slack_refuses_it_too(self):
        from django.core import signing

        self.client.force_login(self.user)
        state = signing.dumps({'workspace_id': self.ws.id}, salt='slack-oauth')
        token = {'ok': True, 'access_token': 'xoxb-new', 'team': {'id': 'T1', 'name': 'Acme'}}
        with mock.patch('agentbuilder.slack.oauth_exchange', return_value=token):
            r = self.client.get(f'/api/agent/workflow/slack/oauth/callback/?code=c&state={state}')
        self.assertIn('reason=team_bound_elsewhere', r['Location'])
        self.assertEqual(Connection.objects.filter(integration='slack').count(), 1)
