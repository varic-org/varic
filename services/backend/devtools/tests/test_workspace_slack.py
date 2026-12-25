"""Slack connected once for the workspace (a row with no project) serves its agents that have no
project: a mention in a channel their trigger names starts them, the answer goes back to the
thread, and the trigger form reads the workspace's Slack -- never another workspace's.

    infra/scripts/backend_tests.sh devtools.tests.test_workspace_slack
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from agentbuilder.models import Connection

from .. import agents_slack, agents_slack_reply
from ..factories import mint_host, workspace_for
from ..models import Agent, AgentTrigger, AgentTurn, WorkspaceCredential


@tag('desktop')
class WorkspaceSlackTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('wslack', 'w@t.com', 'pw')
        self.ws = workspace_for(self.user)
        box, _ = mint_host(self.ws, name='b', work_kinds=['agents'], last_seen_at=timezone.now())
        self.ws.default_box = box
        self.ws.save(update_fields=['default_box'])
        WorkspaceCredential.objects.create(
            workspace=self.ws, extra_provider_keys={'openrouter': 'sk-or-ws'}
        )
        self.conn = Connection(
            owner=self.user, workspace=self.ws, integration='slack', name='Acme',
            public_config={'team_id': 'T1', 'team_name': 'Acme', 'bot_user_id': 'UBOT', 'channels': ['*']},
        )  # fmt: skip
        self.conn.secret_config = {'bot_token': 'xoxb-1'}
        self.conn.save()
        self.agent = Agent.objects.create(
            workspace=self.ws, name='Solo', provider='openrouter', model='m'
        )
        AgentTrigger.objects.create(agent=self.agent, kind='mention', config={'channel_id': 'C9'})
        slack = mock.patch('agentbuilder.slack.SlackClient')
        self.slack = slack.start().return_value
        self.addCleanup(slack.stop)
        named = mock.patch('devtools.agents_slack._name', lambda conn, uid, names: uid)
        named.start()
        self.addCleanup(named.stop)
        for name, result in (('_api', {}), ('_channel_name', 'general')):
            stub = mock.patch(f'devtools.agents_slack.{name}', return_value=result)
            stub.start()
            self.addCleanup(stub.stop)
        self.client.force_login(self.user)

    def test_a_mention_starts_the_workspaces_agent_and_its_answer_goes_back(self):
        from devtools.tasks import agent_slack_mention

        event = {'team_id': 'T1', 'channel': 'C9', 'ts': '1.0', 'thread_ts': '1.0', 'user': 'U1',
                 'text': '<@UBOT> look'}  # fmt: skip
        agent_slack_mention(event)
        turn = AgentTurn.objects.get()
        self.assertEqual(turn.agent_id, self.agent.id)
        self.assertEqual(agents_slack.for_agent(turn.agent), self.conn)
        turn.status, turn.final_text = AgentTurn.Status.DONE, 'Done.'
        turn.save(update_fields=['status', 'final_text'])
        agents_slack_reply.reply(turn)
        posted = self.slack.post_message.call_args
        self.assertEqual((posted.args[0], posted.kwargs.get('thread_ts')), ('C9', '1.0'))

    def test_the_trigger_form_reads_the_workspaces_slack(self):
        r = self.client.get('/api/agents/slack/', {'workspace_id': self.ws.id})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()['connected'], r.json()['shared_from']), (True, ''))
        stranger = User.objects.create_user('x', 'x@t.com', 'pw')
        workspace_for(stranger)
        self.client.force_login(stranger)
        self.assertEqual(self.client.get('/api/agents/slack/').json()['connected'], False)
        r = self.client.get('/api/agents/slack/', {'workspace_id': self.ws.id})
        self.assertEqual(r.status_code, 403)
