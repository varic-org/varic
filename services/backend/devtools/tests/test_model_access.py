"""How a project pays for Claude is a stored choice (`Project.model_access`).

What this file pins:

  * a create that names no choice gets an API key unless it is made from a folder on this
    computer (`test_subscription_only_here.py`); a named one is stored; garbage is a 400;
  * a project not on this computer is never on the subscription: the switch, the create and a token save
    are refused, and a row that already says so spends nothing;
  * the Claude subscription token is stored encrypted on the Anthropic connection beside the
    API key, each revocable without the other, and no read response ever carries it;
  * a project whose calls go through the box LLM proxy cannot choose the subscription or
    store a token;
  * the run gate lets a project that runs here with a subscription token run without GitHub;
  * with `MODEL_ACCESS_SUBSCRIPTION_STORE` off (a team server) no token is accepted
    (`test_model_access_store.py`); every class here runs on the desktop profile with it on,
    and a `local` project here runs on this computer.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_model_access
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import api
from ..credresolve import (
    anthropic_key_for,
    preferred_rows,
    subscription_token_for,
    write_secret,
)
from ..factories import (
    _PRIMARY_KEY,
    _anthropic_ok,
    _gh_ok,
    attach_box,
    give_anthropic,
    give_github,
    mkproject,
    repos_listed,
    workspace_for,
)
from ..models import Project, Workspace

TOKEN = 'sk-ant-oat-FAKE-not-a-real-token'
KEY = 'sk-ant-api-FAKE-not-a-real-key'
SUBSCRIPTION = Project.ModelAccess.SUBSCRIPTION
API_KEY = Project.ModelAccess.API_KEY


@override_settings(
    CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY,
    MODEL_ACCESS_SUBSCRIPTION_STORE=True,
    BOX_RPC_TRANSPORT='inproc',
)
class _Base(TestCase):
    #: Whether a `local` project runs on this computer. Off for the hosted setting, where
    #: none does.
    HERE = True

    def setUp(self):
        # Every credential PUT revalidates what resolves; hermetic, so no vendor is asked.
        for name, verdict in (
            ('devtools.code_hosts.github.repo_access', _gh_ok()),
            ('_validate_anthropic_key', _anthropic_ok()),
        ):
            patcher = patch(name if '.' in name else f'devtools.api.{name}', return_value=verdict)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.user = User.objects.create_user('ma', 'ma@test.com', 'pw')
        self.workspace = workspace_for(self.user)
        self.client.force_login(self.user)

    def project(self, mode='local', access=SUBSCRIPTION, repo=''):
        """A local project runs on this computer, the only kind a subscription is for."""
        project = mkproject(
            owner=self.user,
            name=f'{mode}-{access}',
            github_repo=repo,
            model_access=access,
        )
        if mode == 'local' and self.HERE:
            attach_box(project, this_computer=True)
        return project

    def stuffed(self, project):
        """A token on the row by a road the API does not offer."""
        write_secret(project, 'anthropic', TOKEN, kind='anthropic_subscription')
        return project

    def json(self, method, path, body=None):
        return getattr(self.client, method)(path, data=body, content_type='application/json')

    def put_credentials(self, project, **body):
        return self.json('put', f'/api/devtools/projects/{project.id}/credentials/', body)

    def patch(self, project, **body):
        return self.json('patch', f'/api/devtools/projects/{project.id}/', body)

    def status(self, project):
        return self.client.get(f'/api/devtools/projects/{project.id}/credentials/').json()

    def on_a_box(self, project):
        """The shape whose model calls go through the proxy: assigned to a box, in a
        workspace that runs on boxes."""
        Workspace.objects.filter(pk=project.workspace_id).update(runs_on='box')
        project.workspace.refresh_from_db()
        return attach_box(project)


@tag('desktop')
class TheChoiceIsStoredAtCreate(_Base):
    def setUp(self):
        super().setUp()
        repos_listed(self)

    def create(self, **extra):
        return self.json('post', '/api/devtools/projects/', {'name': 'p', **extra})

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_new_team_project_is_on_an_api_key_and_can_name_nothing_else(self):
        resp = self.create(github_repo='octo/hello')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['model_access'], 'api_key')
        self.assertEqual(Project.objects.get(pk=resp.json()['id']).model_access, API_KEY)
        named = self.create(github_repo='octo/two', model_access='subscription')
        self.assertEqual(named.status_code, 409, named.content)

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_an_unknown_choice_is_a_400_and_creates_nothing(self):
        resp = self.create(github_repo='octo/hello', model_access='barter')
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(Project.objects.count(), 0)


@tag('desktop')
class SwitchingAndStoringAToken(_Base):
    def test_patch_switches_the_choice_both_ways(self):
        project = self.project(access=API_KEY)
        self.assertEqual(self.patch(project, model_access='subscription').status_code, 200)
        project.refresh_from_db()
        self.assertEqual(project.model_access, SUBSCRIPTION)
        changed = self.patch(project, model_access='api_key').json()
        self.assertEqual(changed['model_access'], 'api_key')

    def test_patch_refuses_an_unknown_choice(self):
        project = self.project()
        self.assertEqual(self.patch(project, model_access='barter').status_code, 400)
        project.refresh_from_db()
        self.assertEqual(project.model_access, SUBSCRIPTION)

    def test_a_patch_that_names_no_choice_leaves_it_alone(self):
        project = self.project()
        self.patch(project, name='renamed')
        project.refresh_from_db()
        self.assertEqual(project.model_access, SUBSCRIPTION)

    def test_the_token_is_stored_encrypted_and_status_says_only_that_it_is_set(self):
        project = self.project()
        self.assertFalse(self.status(project)['subscription_set'])
        resp = self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.json()['subscription_set'])
        self.assertEqual(resp.json()['model_access'], 'subscription')
        self.assertEqual(subscription_token_for(project), TOKEN)
        row = preferred_rows(project, 'anthropic')[0]
        self.assertNotIn(TOKEN.encode(), bytes(row.secret_config_enc))

    def test_storing_a_token_does_not_switch_the_project_to_it(self):
        project = self.project(access=API_KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertEqual(self.status(project)['model_access'], 'api_key')

    def test_the_token_and_the_api_key_share_one_record_and_neither_is_the_other(self):
        project = self.project()
        give_anthropic(project, KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertEqual(len(preferred_rows(project, 'anthropic')), 1)
        self.assertEqual(anthropic_key_for(project), KEY)
        self.assertEqual(subscription_token_for(project), TOKEN)

    def test_a_blank_token_changes_nothing(self):
        project = self.project()
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.put_credentials(project, claude_oauth_token='  ')
        self.assertEqual(subscription_token_for(project), TOKEN)

    def test_clearing_the_subscription_leaves_the_api_key(self):
        project = self.project()
        give_anthropic(project, KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        resp = self.put_credentials(project, clear=['subscription'])
        self.assertFalse(resp.json()['subscription_set'])
        self.assertTrue(resp.json()['anthropic_set'])
        self.assertEqual(anthropic_key_for(project), KEY)

    def test_clearing_the_api_key_leaves_the_subscription(self):
        project = self.project()
        give_anthropic(project, KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        resp = self.put_credentials(project, clear=['anthropic'])
        self.assertTrue(resp.json()['subscription_set'])
        self.assertFalse(resp.json()['anthropic_set'])

    def test_clearing_the_only_secret_removes_the_record(self):
        project = self.project()
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.put_credentials(project, clear=['subscription'])
        self.assertEqual(preferred_rows(project, 'anthropic'), [])


@tag('desktop')
class TheTokenIsNeverReadBack(_Base):
    def test_no_read_or_write_response_carries_the_token(self):
        project = self.project()
        pid = project.id
        responses = [
            self.put_credentials(project, claude_oauth_token=TOKEN),
            self.client.get(f'/api/devtools/projects/{pid}/credentials/'),
            self.json('post', f'/api/devtools/projects/{pid}/credentials/revalidate/'),
            self.client.get(f'/api/devtools/projects/{pid}/'),
            self.client.get('/api/devtools/projects/'),
            self.patch(project, model_access='api_key'),
            self.client.get(f'/api/agent/workflow/connections/?project_id={pid}'),
        ]
        self.assertEqual(subscription_token_for(project), TOKEN)
        for resp in responses:
            self.assertNotIn(TOKEN, resp.content.decode(), resp.request['PATH_INFO'])
        listed = responses[-1]
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertEqual(listed.json()[0]['secret_keys'], ['oauth_token'])


@override_settings(PUBLIC_APP_URL='https://varic.test', BOX_RPC_TRANSPORT='redis')
class TheProxyNeverCarriesASubscription(_Base):
    MESSAGE = 'A team project uses an Anthropic API key.'

    def test_a_box_project_cannot_switch_to_the_subscription(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        self.on_a_box(project)
        resp = self.patch(project, model_access='subscription')
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn(self.MESSAGE, resp.json()['detail'])
        project.refresh_from_db()
        self.assertEqual(project.model_access, API_KEY)

    def test_a_box_project_cannot_store_a_token_and_nothing_else_is_written(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        self.on_a_box(project)
        resp = self.put_credentials(project, claude_oauth_token=TOKEN, github_repo='octo/other')
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn(self.MESSAGE, resp.json()['detail'])
        self.assertIsNone(subscription_token_for(project))
        project.refresh_from_db()
        self.assertEqual(project.github_repo, 'octo/hello')

    def test_a_cloud_project_cannot_be_created_on_it_in_a_box_workspace(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(runs_on='box')
        resp = self.json(
            'post',
            '/api/devtools/projects/',
            {'name': 'p', 'github_repo': 'octo/hello', 'model_access': 'subscription'},
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertEqual(Project.objects.count(), 0)

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_a_box_in_a_workspace_that_does_not_run_on_boxes_is_not_the_proxy(self):
        # The desktop profile's shape: the project points at "This computer", and the
        # workspace never cut over.
        project = self.project('local', API_KEY)
        self.assertEqual(self.patch(project, model_access='subscription').status_code, 200)
        self.assertEqual(self.put_credentials(project, claude_oauth_token=TOKEN).status_code, 200)

    @override_settings(VARIC_BOX_LLM_PROXY=False)
    def test_with_the_proxy_off_a_cloud_box_project_still_cannot_choose_it(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        self.on_a_box(project)
        self.assertEqual(self.patch(project, model_access='subscription').status_code, 409)

    def test_a_patch_that_keeps_the_stored_choice_is_not_refused(self):
        project = self.project('cloud', SUBSCRIPTION, repo='octo/hello')
        self.on_a_box(project)
        self.assertEqual(self.patch(project, model_access='subscription').status_code, 200)

    def test_the_run_gate_asks_a_box_project_for_the_api_key_it_will_be_served(self):
        # A stored token must not vouch for a project that runs on an API key.
        project = self.stuffed(self.project('cloud', SUBSCRIPTION, repo='octo/hello'))
        give_github(project, 'ghp_x')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.on_a_box(project)
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.put_credentials(project, anthropic_key=KEY)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))


@tag('desktop')
class TheRunGate(_Base):
    """`api._credentials_valid`: whether what the project runs on is connected."""

    def test_a_local_project_with_a_subscription_token_runs_without_github(self):
        project = self.project('local', SUBSCRIPTION)
        self.assertFalse(api._credentials_valid(project))
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))

    def test_a_stored_token_does_not_vouch_for_a_local_project_on_an_api_key(self):
        project = self.project('local', API_KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_cloud_row_on_the_subscription_needs_an_api_key_not_its_token(self):
        project = self.stuffed(self.project('cloud', SUBSCRIPTION, repo='octo/hello'))
        give_github(project, 'ghp_x')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.put_credentials(project, anthropic_key=KEY)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))

    @override_settings(BOX_RPC_TRANSPORT='redis')
    def test_a_cloud_project_on_an_api_key_is_not_satisfied_by_a_token(self):
        project = self.stuffed(self.project('cloud', API_KEY, repo='octo/hello'))
        give_github(project, 'ghp_x')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
