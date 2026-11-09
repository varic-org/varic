"""On this computer every hosted workspace is its own, as in Slack: what was stored under Acme
is neither listed nor spent while Beta is active, and switching back brings it all back.

    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_workspace_isolation
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import override_settings, tag
from django.utils import timezone

from agentbuilder.models import Connection, Skill
from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION, GITHUB

from .. import agents, agents_chatgpt, agents_github, agents_socket, agents_triggers, team_link
from ..connection_scope import first
from ..credresolve import (
    chatgpt_auth_for,
    github_token_for,
    resolved_keys,
    server_for,
    subscription_token_for,
    write_secret,
)
from ..factories import workspace_for
from ..models import (
    Agent,
    AgentTrigger,
    DevToolsConversation,
    WorkspaceCredential,
)
from .test_cloud_workspace_tag import TOKEN, _Tagged, switch_to

ACME, BETA = 7, 8
API = '/api/devtools'


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class OneWorkspaceAtATime(_Tagged):
    def setUp(self):
        super().setUp()
        self.user = User.objects.get()
        self.ws = workspace_for(self.user)

    def stash_acme(self):
        """Everything a person keeps on this computer, made while Acme is active."""
        switch_to(ACME)
        ws, user = self.ws, self.user
        Connection.objects.create(
            owner=user, workspace=ws, integration='slack', name='Slack',
            public_config={'team_id': 'T1', 'channels': ['*']},
            secret_config={'bot_token': 'xoxb-acme', 'app_token': 'xapp-acme'},
        )  # fmt: skip
        write_secret(None, GITHUB, 'ghp_acme', workspace=ws, owner=user)
        write_secret(None, ANTHROPIC, 'sk-ant-oat-acme', ANTHROPIC_SUBSCRIPTION, workspace=ws,
                     owner=user)  # fmt: skip
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=ws)
        row.extra_provider_keys = {'openai': 'sk-acme'}
        row.endpoint = {'base_url': 'http://127.0.0.1:9/v1', 'models': ['m']}
        row.save()
        agents_chatgpt.save(None, '{"acme": true}', ws)
        Skill.objects.create(owner=user, workspace=ws, name='Acme lens')
        project = self.create(repo_path=str(self.repo)).json()['id']
        agent = self.new_agent('Helper')
        chat = DevToolsConversation.objects.create(owner=user, workspace=ws)
        return project, agent, chat

    def held(self):
        """What this computer would spend or show right now, for the workspace with no project."""
        ws = self.ws
        return {
            'slack': first(None, 'slack', ws) is not None,
            'socket': list(agents_socket._rows()) != [],
            'github': github_token_for(None, workspace=ws),
            'subscription': subscription_token_for(None, workspace=ws),
            'keys': {p for p, (_, whose) in resolved_keys(None, workspace=ws).items()},
            'chatgpt': chatgpt_auth_for(None, workspace=ws),
            'server': server_for(None, workspace=ws, model='').get('base_url'),
            'skills': 'Acme lens' in {s.name for s in Skill.objects.filter(workspace=ws)}
            and 'Acme lens' in {s['name'] for s in self.client.get(
                f'/api/agent/workflow/skills/?workspace_id={ws.id}').json()},
        }  # fmt: skip

    def test_beta_sees_and_spends_none_of_acmes_and_switching_back_restores_it(self):
        project, agent, chat = self.stash_acme()
        acme = self.held()
        self.assertEqual(
            acme,
            {'slack': True, 'socket': True, 'github': 'ghp_acme',
             'subscription': 'sk-ant-oat-acme', 'keys': {'openai'}, 'chatgpt': '{"acme": true}',
             'server': 'http://127.0.0.1:9', 'skills': True},
        )  # fmt: skip

        switch_to(BETA)
        self.assertEqual(
            self.held(),
            {'slack': False, 'socket': False, 'github': None, 'subscription': None,
             'keys': set(), 'chatgpt': '', 'server': None, 'skills': False},
        )  # fmt: skip
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.client.get(f'{API}/projects/{project}/').status_code, 404)
        self.assertNotIn(agent, self.agents_listed())
        self.assertEqual(self.client.get(f'/api/agents/{agent}/').status_code, 404)
        chats = self.client.get(f'{API}/workspaces/{self.ws.id}/conversations/').json()
        self.assertEqual(chats, [])
        url = f'{API}/workspaces/{self.ws.id}/conversations/{chat.id}/messages/'
        self.assertEqual(self.client.get(url).status_code, 404)

        switch_to(ACME)
        self.assertEqual(self.held(), acme)
        self.assertEqual(self.listed(), [project])
        self.assertIn(agent, self.agents_listed())
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_signed_out_shows_only_what_was_made_signed_out(self):
        self.stash_acme()
        team_link.forget()
        self.assertEqual(
            self.held(),
            {'slack': False, 'socket': False, 'github': None, 'subscription': None,
             'keys': set(), 'chatgpt': '', 'server': None, 'skills': False},
        )  # fmt: skip
        self.assertEqual(self.listed(), [])

    def test_beta_holds_its_own_of_each(self):
        self.stash_acme()
        switch_to(BETA)
        write_secret(None, GITHUB, 'ghp_beta', workspace=self.ws, owner=self.user)
        self.assertEqual(github_token_for(None, workspace=self.ws), 'ghp_beta')
        self.new_agent('Helper')  # the same name is Beta's to use
        switch_to(ACME)
        self.assertEqual(github_token_for(None, workspace=self.ws), 'ghp_acme')

    def test_an_agent_of_a_workspace_not_signed_in_here_does_not_run(self):
        _, agent_id, _ = self.stash_acme()
        agent = Agent.objects.get(pk=agent_id)
        due = AgentTrigger.objects.create(agent=agent, kind='schedule', enabled=True,
                                          config={'cron': '0 9 * * *'},
                                          next_fire_at=timezone.now())  # fmt: skip
        skills = {f'skills/s{n}/SKILL.md': 'x' for n in range(3)}  # due a tidy
        Agent.objects.filter(pk=agent.pk).update(proactive=1, memory=skills,
                                                 proactive_at=timezone.now() - timedelta(hours=2))  # fmt: skip
        switch_to(BETA)  # signed in to Beta alone
        with self.assertRaisesMessage(ValueError, 'does not run on this computer'):
            agents.start_turn(agent, 'hello')
        with (
            patch.object(agents, 'start_turn') as start,
            patch.object(agents_triggers, 'fire') as fire,
        ):
            agents_triggers.tick()
        fire.assert_not_called()
        start.assert_not_called()
        self.assertEqual(AgentTrigger.objects.get(pk=due.pk).next_fire_at, due.next_fire_at)

    def test_a_workspace_with_no_github_has_none_whatever_gh_is_signed_in_to(self):
        self.stash_acme()
        ctx = SimpleNamespace(project=None, workspace=self.ws, runs_here=True)
        gh = SimpleNamespace(returncode=0, stdout='gho_person\n', stderr='')
        with (
            patch('shutil.which', return_value='/usr/local/bin/gh'),
            patch('subprocess.run', return_value=gh) as run,
        ):
            switch_to(BETA)
            self.assertEqual(agents_github.token(ctx), '')
            self.assertFalse(agents_github.available(ctx, ['o/r']))
        run.assert_not_called()
        self.assertEqual(agents_github.no_github(), 'Connect GitHub for this workspace first.')

    def test_what_was_stored_before_any_workspace_is_the_first_ones(self):
        team_link.forget()
        write_secret(None, GITHUB, 'ghp_early', workspace=self.ws, owner=self.user)
        WorkspaceCredential.objects.create(workspace=self.ws)
        res = self.client_class().post(
            f'{API}/host/team-pass/',
            {'workspace': {'id': ACME, 'name': 'Acme'}, 'pass': None, 'reason': 'offline'},
            content_type='application/json',
            HTTP_X_VARIC_HOST_TOKEN=TOKEN,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(github_token_for(None, workspace=self.ws), 'ghp_early')
        self.assertEqual(WorkspaceCredential.objects.get().cloud_workspace_id, ACME)
        switch_to(BETA)
        self.assertIsNone(github_token_for(None, workspace=self.ws))
