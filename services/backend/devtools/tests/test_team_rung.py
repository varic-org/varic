"""On the desktop, local work spends keys in this order: the project's, then just me (this
computer's own), then the active hosted workspace's team key through its pass, else it waits.

The team step spends the pass token at the hosted proxy's address, never a key. It exists
only on the desktop, only while the pass is live, and only for work of the workspace the pass
is for. A vendor key in the process environment is never a step.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_team_rung
"""

import os
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import agents_login, team_link, vendor_route, workspace_keys
from ..credresolve import anthropic_key_for, model_key, resolved_keys, route_for, server_for
from ..factories import mkproject, workspace_for
from ..models import ProjectCredential, RunnerToken

PASS = 'vmp_' + 'p' * 40
PROXY = 'https://varic.example/llm'
HOST_TOKEN = 'h' * 64


def push(workspace_id=7, vendors=('anthropic', 'openai', 'endpoint'), hours=12):
    team_link.push(
        {'id': workspace_id, 'name': 'Acme'},
        {
            'token': PASS,
            'prefix': PASS[:12],
            'vendors': list(vendors),
            'base_urls': {v: f'{PROXY}/{v}' for v in vendors},
            'expires_at': timezone.now() + timedelta(hours=hours),
        },
        '',
    )


@tag('desktop')
@override_settings(VARIC_HOST_TOKEN=HOST_TOKEN)
class TheTeamStep(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.project = mkproject(
            owner=self.user, name='Mine', execution_mode='local', cloud_workspace_id=7
        )
        env = patch.dict(
            os.environ, {'ANTHROPIC_API_KEY': 'sk-server', 'OPENAI_API_KEY': 'sk-server'}
        )
        env.start()
        self.addCleanup(env.stop)

    def just_me(self, **keys):
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            for provider, key in keys.items():
                workspace_keys.save(self.user, self.ws, provider, key)

    def test_with_nothing_held_anywhere_the_work_waits_whatever_the_environment_holds(self):
        self.assertEqual(resolved_keys(self.project), {})
        self.assertIsNone(model_key('anthropic', self.project))
        self.assertIsNone(anthropic_key_for(self.project))
        self.assertIsNone(anthropic_key_for(None, workspace=self.ws))

    def test_the_team_pass_is_the_last_step(self):
        push()
        self.assertEqual(
            resolved_keys(self.project), {'anthropic': (PASS, 'team'), 'openai': (PASS, 'team')}
        )
        self.just_me(openai='sk-oai-me')
        self.assertEqual(resolved_keys(self.project)['openai'], ('sk-oai-me', 'workspace'))
        self.assertEqual(resolved_keys(self.project)['anthropic'], (PASS, 'team'))

    @override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, PERSONAL_LOGINS_STORE=True)
    def test_a_login_on_this_computer_is_just_me_not_the_team(self):
        from ..credresolve import key_sources
        from ..models import WorkspaceCredential

        push()
        self.assertEqual(key_sources(self.project), {'anthropic': 'team', 'openai': 'team'})
        self.just_me(subscription='oat-me')
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
        row.chatgpt_auth = '{"tokens": {}}'
        row.save()
        self.assertEqual(
            key_sources(self.project), {'anthropic': 'workspace', 'openai': 'workspace'}
        )

    def test_the_project_key_beats_both(self):
        push()
        self.just_me(openai='sk-oai-me')
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-oai-project'}
        cred.save()
        self.project.ai_source = 'own'
        self.project.save()
        self.project.refresh_from_db()
        self.assertEqual(resolved_keys(self.project)['openai'], ('sk-oai-project', 'project'))

    def test_a_project_of_another_workspace_gets_no_team_step(self):
        push(workspace_id=8)
        self.assertEqual(resolved_keys(self.project), {})
        self.project.cloud_workspace_id = None
        self.assertEqual(resolved_keys(self.project), {})

    def test_work_with_no_project_spends_the_active_workspaces_pass(self):
        push()
        self.assertEqual(resolved_keys(None, workspace=self.ws)['openai'], (PASS, 'team'))

    def test_an_agent_with_no_project_spends_only_the_team_it_is_tagged_with(self):
        from .. import execution
        from ..models import Agent

        push()
        agent = Agent.objects.create(workspace=self.ws, name='Solo', provider='openai')
        for ws_id, login in ((7, {'provider': 'openai', 'key': PASS, 'base_url': f'{PROXY}/openai'}),
                           (8, None), (None, None)):  # fmt: skip
            agent.cloud_workspace_id = ws_id
            ctx = execution.Context(self.ws, None, None, agent)
            self.assertEqual(agents_login.for_box(ctx, 'openai'), login, ws_id)
            self.assertEqual(bool(agents_login._server(ctx, '')), ws_id == 7, ws_id)

    def test_every_sdk_client_built_on_the_pass_dials_the_proxy_never_the_vendor(self):
        # The workflow key path, the council and the extension build all call
        # `vendor_http.anthropic_client(key)` with no address of their own.
        from llm_core import vendor_http
        from llm_core.providers.base import VendorRefused

        push()
        key = anthropic_key_for(self.project)
        self.assertEqual(str(vendor_http.anthropic_client(key).base_url).rstrip('/'),
                         f'{PROXY}/anthropic')  # fmt: skip
        team_link.forget()
        with self.assertRaises(VendorRefused):
            vendor_http.anthropic_client(key)

    def test_check_now_never_sends_the_pass_and_says_whose_key_acts(self):
        push()
        self.client.force_login(self.user)
        with patch('httpx.get') as sent:
            res = self.client.post(
                f'/api/devtools/projects/{self.project.id}/credentials/check/',
                data={'vendor': 'openai'},
                content_type='application/json',
            )
        sent.assert_not_called()
        self.assertEqual(res.status_code, 409, res.content)
        self.assertIn("Acme's team key", res.json()['detail'])

    def test_setup_on_this_computer_gets_the_pass_with_the_proxy_address(self):
        from types import SimpleNamespace

        from .. import local_box, setup_models
        from ..api import host_work

        push()
        self.project.model_access = 'api_key'
        host = SimpleNamespace(this_computer=True, id=self.project.box_id)
        for provider, model in (('anthropic', 'claude-x'), ('openai', 'gpt-x')):
            chosen = {'model': model, 'stronger': '', 'provider': provider}
            with patch.object(local_box, 'runs_here', return_value=True), \
                    patch.object(local_box, 'repo_path', return_value='/r'), \
                    patch.object(setup_models, 'models_for', return_value=chosen):  # fmt: skip
                got = host_work._here(host, self.project, secret=True)
            self.assertEqual(got['llm_token'], PASS, provider)
            self.assertEqual(got['llm_base_urls'], {provider: f'{PROXY}/{provider}'})

    def test_a_decision_never_sends_the_pass_to_a_vendor(self):
        from llm_core.providers import vendor_complete

        from .. import decide

        push(vendors=('openai', 'openrouter'))
        # The Decisions APIs are not paths the proxy opens: the pass is no decision model.
        self.assertEqual(decide.which(self.project), ('', '', ''))
        self.project.decision_model = 'llm:openrouter/openai/gpt-5.4-nano'
        reply = type('R', (), {'text': '{"choice": "a", "confidence": 0.9}'})()
        with patch('requests.post') as direct, \
                patch.object(vendor_complete, 'complete', return_value=reply) as call:  # fmt: skip
            self.assertEqual(decide.choice(self.project, 'pick', {'a': 'A'}, 'x'), ('a', 0.9))
        direct.assert_not_called()
        self.assertEqual(call.call_args.kwargs['base_url'], f'{PROXY}/openrouter')

    def test_an_expired_or_offline_pass_is_no_step(self):
        push(hours=-1)
        self.assertEqual(resolved_keys(self.project), {})
        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')
        self.assertEqual(resolved_keys(self.project), {})

    def test_the_pass_is_spent_at_the_proxy_and_a_key_at_its_vendor(self):
        push()
        self.assertEqual(route_for('openai', PASS), f'{PROXY}/openai')
        self.assertEqual(route_for('openai', 'sk-oai-me'), '')
        self.assertEqual(vendor_route.target(self.project, 'openai'), (f'{PROXY}/openai', PASS))
        self.just_me(openai='sk-oai-me')
        self.assertEqual(vendor_route.target(self.project, 'openai'), (None, 'sk-oai-me'))

    def test_the_teams_model_server_is_reached_through_the_proxy(self):
        push()
        self.assertEqual(
            server_for(self.project, model=''),
            {'base_url': f'{PROXY}/endpoint', 'auth_token': PASS},
        )
        push(vendors=('openai',))
        self.assertEqual(server_for(self.project, model=''), {})

    def test_an_agent_login_carries_the_proxy_address(self):
        push()
        ctx = type(
            'Ctx',
            (),
            {'project': self.project, 'workspace': self.ws, 'runs_here': True, 'agent': None},
        )()
        self.assertEqual(
            agents_login.for_box(ctx, 'openai'),
            {'provider': 'openai', 'key': PASS, 'base_url': f'{PROXY}/openai'},
        )
        self.just_me(openai='sk-oai-me')
        self.assertEqual(
            agents_login.for_box(ctx, 'openai'), {'provider': 'openai', 'key': 'sk-oai-me'}
        )

    def test_a_runner_is_served_the_proxy_address_for_team_vendors_only(self):
        push()
        self.just_me(openai='sk-oai-me')
        token = RunnerToken.objects.create(project=self.project).token
        with override_settings(VARIC_BOX_LLM_PROXY=False):
            res = self.client.get(
                '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token}'
            )
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body['provider_keys'], {'anthropic': PASS, 'openai': 'sk-oai-me'})
        self.assertEqual(body['llm_base_urls'], {'anthropic': f'{PROXY}/anthropic'})

    def test_work_waiting_on_an_unreachable_team_says_so_by_name(self):
        from ..host_work_gate import credential_missing
        from ..models import HostWork

        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')
        work = HostWork(kind=HostWork.Kind.SETUP, project=self.project)
        self.assertEqual(
            credential_missing(work),
            "Needs Acme's team key — Varic can't reach your server right now. It starts on "
            "its own when you're back online.",
        )
        push()
        self.assertEqual(credential_missing(work), '')


class NotOnHosted(TestCase):
    @override_settings(VARIC_HOST_TOKEN='')
    def test_hosted_never_has_a_team_step(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        user = User.objects.create_user('h', 'h@example.com', 'pw')
        project = mkproject(owner=user, name='Cloud', cloud_workspace_id=7)
        push()
        self.assertEqual(resolved_keys(project), {})
        self.assertEqual(route_for('openai', PASS), '')
        self.assertEqual(server_for(project, model=''), {})
