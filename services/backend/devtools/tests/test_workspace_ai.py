"""A project's AI: its own keys or its workspace's (`Project.ai_source`), the workspace's default
harness, and the workspace's own model server -- each a project override over a workspace
setting, through the one resolver (CONTRACT.md D3).

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_workspace_ai
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import api, readiness, vendor_route, workspace_keys
from ..credresolve import (
    anthropic_key_for,
    chatgpt_auth_for,
    github_token_for,
    model_keys,
    server_for,
    subscription_token_for,
)
from ..endpoint_checks_harness import finished_run, public_dns, tested
from ..factories import give_anthropic, give_github, mkproject, workspace_for
from ..models import (
    DevToolsHarness,
    Project,
    ProjectCredential,
    WorkspaceCredential,
    WorkspaceMembership,
)

OWN_SERVER = {'base_url': 'https://own.example', 'auth_token': 't-own', 'models': ['a']}
WS_SERVER = {'base_url': 'https://ws.example', 'auth_token': 't-ws', 'models': ['b']}


def _vendor_says_yes():
    return mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[])


class _Workspace(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@t.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.member = User.objects.create_user('member', 'm@t.com', 'pw')
        WorkspaceMembership.objects.create(
            workspace=self.ws,
            user=self.member,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.project = mkproject(name='acme', owner=self.owner, github_repo='o/acme')

    def _workspace_keys(self, **keys):
        with _vendor_says_yes():
            for provider, key in keys.items():
                workspace_keys.save(self.owner, self.ws, provider, key)

    def _choose(self, source):
        Project.objects.filter(pk=self.project.pk).update(ai_source=source)
        self.project.refresh_from_db()


@tag('desktop')
@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True, PERSONAL_LOGINS_STORE=True)
class AISourceTest(_Workspace):
    def setUp(self):
        super().setUp()
        self._workspace_keys(anthropic='sk-ant-ws', openai='sk-oai-ws', subscription='oat-ws')
        give_anthropic(self.project, key='sk-ant-own')
        cred = ProjectCredential.objects.create(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-oai-own'}
        cred.chatgpt_auth = '{"own": true}'
        cred.save()

    def test_own_spends_the_projects_keys_first(self):
        self._choose('own')
        self.assertEqual(anthropic_key_for(self.project), 'sk-ant-own')
        self.assertEqual(model_keys(self.project)['openai'], 'sk-oai-own')
        self.assertEqual(chatgpt_auth_for(self.project), '{"own": true}')

    def test_workspace_skips_every_model_key_the_project_holds(self):
        self._choose('workspace')
        self.assertEqual(anthropic_key_for(self.project), 'sk-ant-ws')
        self.assertEqual(
            model_keys(self.project), {'anthropic': 'sk-ant-ws', 'openai': 'sk-oai-ws'}
        )
        self.assertEqual(subscription_token_for(self.project), 'oat-ws')
        self.assertEqual(chatgpt_auth_for(self.project), '')

    def test_github_is_not_a_model_account_and_stays_the_projects(self):
        give_github(self.project, token='ghp_own')
        self._choose('workspace')
        self.assertEqual(github_token_for(self.project), 'ghp_own')

    def test_never_chosen_reads_as_what_the_project_holds(self):
        self.client.force_login(self.owner)
        out = self.client.get(f'/api/devtools/projects/{self.project.id}/').json()
        self.assertEqual(out['ai_source'], 'own')
        keyless = mkproject(name='bare', owner=self.owner, github_repo='o/bare')
        out = self.client.get(f'/api/devtools/projects/{keyless.id}/').json()
        self.assertEqual(out['ai_source'], 'workspace')

    def test_the_choice_is_saved_and_a_bad_word_refused(self):
        self.client.force_login(self.owner)
        url = f'/api/devtools/projects/{self.project.id}/'
        r = self.client.patch(url, data={'ai_source': 'workspace'}, content_type='application/json')
        self.assertEqual((r.status_code, r.json()['ai_source']), (200, 'workspace'))
        self.project.refresh_from_db()
        self.assertEqual(anthropic_key_for(self.project), 'sk-ant-ws')
        r = self.client.patch(url, data={'ai_source': 'mine'}, content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_saving_a_key_on_the_project_picks_its_own_keys(self):
        self._choose('workspace')
        self.client.force_login(self.owner)
        with mock.patch.object(api, '_revalidate_credential'):
            r = self.client.put(
                f'/api/devtools/projects/{self.project.id}/credentials/',
                data={'provider_keys': {'google': 'g-own'}},
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 200, r.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.ai_source, 'own')
        self.assertEqual(model_keys(self.project)['google'], 'g-own')

    def test_the_checklist_says_where_the_key_goes(self):
        self._choose('workspace')
        self.assertEqual(readiness._keys_live(self.project), 'Workspace settings → AI providers')
        self._choose('own')
        self.assertEqual(readiness._keys_live(self.project), 'Settings → AI')
        self.assertIn('workspace', readiness.NO_KEY_YET)

    def test_the_workspace_says_whether_it_stores_a_subscription(self):
        self.client.force_login(self.member)
        body = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/ai-keys/').json()
        self.assertTrue(body['subscription_store'])
        with override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False):
            body = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/ai-keys/').json()
        self.assertFalse(body['subscription_store'])


@tag('desktop')
class WorkspaceHarnessTest(_Workspace):
    def _patch(self, user, **data):
        self.client.force_login(user)
        return self.client.patch(
            f'/api/devtools/workspaces/{self.ws.id}/', data=data, content_type='application/json'
        )

    def test_a_member_saves_the_default_harness_and_reads_it_back(self):
        r = self._patch(self.member, harness_id='codex')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['harness_id'], 'codex')
        self.assertEqual(r.json()['harness_name'], DevToolsHarness.objects.get(pk='codex').name)
        listed = {w['id']: w for w in self.client.get('/api/devtools/workspaces/').json()}
        self.assertEqual(listed[self.ws.id]['harness_id'], 'codex')
        self.assertEqual(self._patch(self.member, harness_id='').json()['harness_id'], None)

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_only_a_builtin_or_one_of_the_teams_own(self):
        theirs = DevToolsHarness.objects.create(
            id='x' * 32, name='Theirs', owner=self.owner, worker_model='w', review_model='r'
        )
        self.assertEqual(self._patch(self.member, harness_id=theirs.id).status_code, 400)
        self.assertEqual(self._patch(self.member, harness_id='nope').status_code, 400)
        ours = DevToolsHarness.objects.create(
            id='t' * 32, name='Ours', workspace=self.ws, worker_model='w', review_model='r'
        )
        r = self._patch(self.member, harness_id=ours.id)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['harness_id'], ours.id)

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_on_this_computer_the_workspace_row_takes_the_persons_own(self):
        # The desktop profile: its workspace row is this computer's alone (the team's default is
        # the Varic server's, on the pass), and it holds no team harness to name instead.
        mine = DevToolsHarness.objects.create(
            id='d' * 32, name='Mine', owner=self.owner, worker_model='w', review_model='r'
        )
        r = self._patch(self.owner, harness_id=mine.id)
        self.assertEqual((r.status_code, r.json()['harness_id']), (200, mine.id))

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_private_harness_is_never_the_workspaces_an_admins_included(self):
        for user in (self.member, self.owner):
            mine = DevToolsHarness.objects.create(
                id=f'{user.id:032x}', name='Mine', owner=user, worker_model='w', review_model='r'
            )
            r = self._patch(user, harness_id=mine.id)
            self.assertEqual(r.status_code, 400, user.username)
            self.assertIn('Make it a team harness', r.json()['detail'])
        self.ws.refresh_from_db()
        self.assertIsNone(self.ws.harness_id)

    def test_renaming_stays_an_admins(self):
        self.assertEqual(self._patch(self.member, name='Mine').status_code, 403)

    def test_a_project_with_no_harness_runs_the_workspaces(self):
        self.project.harness = None
        self.project.save(update_fields=['harness'])
        self.ws.harness = DevToolsHarness.objects.get(pk='codex')
        self.ws.save()
        self.project.refresh_from_db()
        self.assertEqual(api._harness_config(self.project)['name'], self.ws.harness.name)
        self.project.harness = DevToolsHarness.objects.get(pk='gemini')
        self.assertEqual(api._harness_config(self.project)['name'], self.project.harness.name)


@tag('desktop')
class WorkspaceServerTest(_Workspace):
    def setUp(self):
        super().setUp()
        self.url = f'/api/devtools/workspaces/{self.ws.id}/endpoint/'

    def test_a_member_connects_reads_and_disconnects_the_workspaces_server(self):
        self.client.force_login(self.member)
        # The save adopts a finished Test server run the member started (R553).
        finished_run(self.member, None, base_url='https://gpu.example/v1', token='k',
                     verdict=tested(models=('qwen3:8b',)))  # fmt: skip
        with mock.patch('socket.getaddrinfo', side_effect=public_dns):
            r = self.client.put(
                self.url,
                data={'base_url': 'https://gpu.example/v1', 'token': 'k'},
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn('"k"', r.content.decode())
        status = self.client.get(self.url).json()
        self.assertEqual((status['connected'], status['models']), (True, ['qwen3:8b']))
        self.assertEqual(server_for(None, workspace=self.ws, model='')['auth_token'], 'k')
        self.assertFalse(self.client.delete(self.url).json()['connected'])
        self.assertEqual(server_for(None, workspace=self.ws, model=''), {})

    def test_an_outsider_and_an_untested_server(self):
        self.client.force_login(self.member)
        with mock.patch('socket.getaddrinfo', side_effect=public_dns):
            r = self.client.put(
                self.url,
                data={'base_url': 'https://x.example', 'token': ''},
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 409)  # test first
        self.client.force_login(User.objects.create_user('s', 's@t.com', 'pw'))
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_the_projects_own_server_overrides_the_workspaces(self):
        row = WorkspaceCredential.objects.create(workspace=self.ws)
        row.endpoint = WS_SERVER
        row.save()
        self.assertEqual(
            vendor_route.served(self.project, model='')['base_url'], 'https://ws.example'
        )
        cred = ProjectCredential.objects.create(project=self.project)
        cred.endpoint = OWN_SERVER
        cred.save()
        self.project.refresh_from_db()
        self.assertEqual(vendor_route.connection(self.project, '')['token'], 't-own')
        self._choose('workspace')
        self.assertEqual(vendor_route.connection(self.project, '')['token'], 't-ws')
        self.assertEqual(
            vendor_route.served(None, self.ws, model='')['base_url'], 'https://ws.example'
        )
