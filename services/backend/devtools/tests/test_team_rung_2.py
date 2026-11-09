"""A team key never leaves the server, and one key chain answers every reader.

* hosted, a runner not under a box gets the project's own keys only: the workspace's are
  the team's, and a runner token is not a pass;
* on the desktop, a project on a Claude sign-in is not handed the team pass and its proxy
  address for Anthropic beside the sign-in;
* "which kind of Claude" reads the same chain as "which key": a team key is an API key held.

  infra/scripts/backend_tests_sqlite.sh devtools.tests.test_team_rung_2
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from credentials_core import ANTHROPIC

from .. import local_box, team_link, workspace_keys
from ..credresolve import model_access_of, write_secret
from ..factories import mkproject, workspace_for
from ..models import ProjectCredential, RunnerToken, WorkspaceCredential
from .test_team_rung import HOST_TOKEN, PASS, PROXY, push


def fetch(client, project):
    token = RunnerToken.objects.create(project=project).token
    with override_settings(VARIC_BOX_LLM_PROXY=False):
        return client.get('/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token}')


@override_settings(VARIC_HOST_TOKEN='')
class HostedRunnerGetsNoTeamKey(TestCase):
    def test_a_runner_not_under_a_box_gets_the_projects_own_keys_only(self):
        admin = User.objects.create_user('admin', 'a@example.com', 'pw')
        ws = workspace_for(admin)
        write_secret(None, ANTHROPIC, 'sk-ant-team-SECRET', workspace=ws, owner=admin)
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=ws)
        row.extra_provider_keys = {'openai': 'sk-oai-team-SECRET', 'google': 'g-team-SECRET'}
        row.endpoint = {'base_url': 'https://models.acme.test', 'auth_token': 'srv-team-SECRET'}
        row.save()
        project = mkproject(owner=admin, name='P', workspace=ws)
        cred, _ = ProjectCredential.objects.get_or_create(project=project)
        cred.extra_provider_keys = {'openai': 'sk-oai-own'}
        cred.save()

        res = fetch(self.client, project)

        self.assertEqual(res.status_code, 200, res.content)
        self.assertNotIn(b'SECRET', res.content)
        body = res.json()
        self.assertEqual(body['provider_keys'], {'openai': 'sk-oai-own'})
        self.assertIsNone(body['anthropic_key'])
        self.assertFalse(body['endpoint'])


@tag('desktop')
@override_settings(
    VARIC_HOST_TOKEN=HOST_TOKEN, MODEL_ACCESS_SUBSCRIPTION_STORE=True, PERSONAL_LOGINS_STORE=True
)
class OnTheDesktop(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.project = mkproject(
            owner=self.user,
            name='Mine',
            execution_mode='local',
            cloud_workspace_id=7,
            model_access='subscription',
        )

    def just_me(self, **keys):
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            for provider, key in keys.items():
                workspace_keys.save(self.user, self.ws, provider, key)

    def test_a_claude_sign_in_is_not_handed_the_team_pass_or_its_proxy(self):
        push(vendors=('anthropic', 'openai'))
        self.just_me(subscription='oat-me')
        with patch.object(local_box, 'runs_here', return_value=True):
            res = fetch(self.client, self.project)
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('subscription', 'oat-me'))
        self.assertIsNone(body['anthropic_key'])
        self.assertEqual(body['provider_keys'], {'openai': PASS})
        self.assertEqual(body['llm_base_urls'], {'openai': f'{PROXY}/openai'})

    def test_a_team_anthropic_key_is_an_api_key_held(self):
        push(vendors=('anthropic',))
        self.assertEqual(model_access_of(self.project), 'api_key')
        self.just_me(subscription='oat-me')
        self.assertEqual(model_access_of(self.project), 'subscription')

    def test_a_sign_in_here_beats_the_team_key_whatever_was_chosen(self):
        push(vendors=('anthropic',))
        self.project.model_access = 'api_key'
        self.project.save(update_fields=['model_access'])
        self.assertEqual(model_access_of(self.project), 'api_key')  # the team's, nothing here
        self.just_me(subscription='oat-me')
        self.assertEqual(model_access_of(self.project), 'subscription')

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_the_landing_chat_spends_a_sign_in_here_before_the_team_key(self):
        """R595/R613: a chat with no project (its turns and its compaction) on this computer:
        just me before the team, and the label says whose. The team key only when nothing here."""
        from .. import chat_workspace
        from ..credresolve import key_sources

        push(vendors=('anthropic',))
        claude = 'claude-sonnet-4-6'
        self.assertFalse(chat_workspace.holds_subscription(self.ws, claude))
        self.assertEqual(chat_workspace.claude_key(self.ws), PASS)
        self.assertEqual(key_sources(None, self.ws), {'anthropic': 'team'})
        self.just_me(subscription='oat-me')
        self.assertTrue(chat_workspace.holds_subscription(self.ws, claude))
        self.assertEqual(key_sources(None, self.ws), {'anthropic': 'workspace'})
        self.just_me(anthropic='sk-ant-me')
        self.assertFalse(chat_workspace.holds_subscription(self.ws, claude))
        self.assertEqual(chat_workspace.claude_key(self.ws), 'sk-ant-me')

    def test_a_claude_project_paying_with_the_team_key_passes_the_run_gate(self):
        """R635: the team pass is a Claude key held -- the run gate and the status say so, and
        an OpenAI team key acts for the project without being drawn as its own."""
        from .. import api
        from ..factories import builtin_harness

        push(vendors=('anthropic', 'openai'))
        self.project.model_access = 'api_key'
        self.project.harness = builtin_harness('claude')
        self.project.save(update_fields=['model_access', 'harness'])
        status = api._credential_status_out(self.project)
        self.assertEqual(
            (status.anthropic_set, status.anthropic_valid, status.provider_keys_set),
            (True, True, ['openai']),
        )
        self.assertEqual(status.key_tails, {})
        with patch.object(local_box, 'runs_here', return_value=True):
            self.assertTrue(api._credentials_valid(self.project))
