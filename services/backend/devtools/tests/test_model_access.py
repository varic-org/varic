"""How a project pays for Claude is a stored choice (`Project.model_access`), on either plane.

What this file pins:

  * a create that names no choice gets an API key unless it is made from a folder on this
    computer (`test_subscription_only_here.py`); a named one is stored; garbage is a 400;
  * a cloud project is never on the subscription: the switch, the create and a token save
    are refused, and a row that already says so spends nothing;
  * the Claude subscription token is stored encrypted on the Anthropic connection beside the
    API key, each revocable without the other, and no read response ever carries it;
  * the runner's credential fetch (C4) answers `auth_mode` from the stored choice for all
    four combinations, serves the token only to a project that chose it, and 404s when
    nothing at all resolves;
  * a project whose calls go through the box LLM proxy is never handed a token, whatever is stored;
  * the run gate lets a project that runs here with a subscription token run without GitHub;
  * with `MODEL_ACCESS_SUBSCRIPTION_STORE` off (hosted) no token is accepted or served and
    a cloud project cannot choose the subscription, while a local one answers as it always
    did (`test_model_access_store.py`); every class here runs with it on, as the desktop
    profile does, and a `local` project here runs on this computer.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_model_access
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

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
    workspace_for,
)
from ..models import HostWork, Project, RunnerToken, Workspace

TOKEN = 'sk-ant-oat-FAKE-not-a-real-token'
KEY = 'sk-ant-api-FAKE-not-a-real-key'
SUBSCRIPTION = Project.ModelAccess.SUBSCRIPTION
API_KEY = Project.ModelAccess.API_KEY


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY, MODEL_ACCESS_SUBSCRIPTION_STORE=True)
class _Base(TestCase):
    #: Whether a `local` project runs on this computer. Off for the hosted setting, where
    #: none does.
    HERE = True

    def setUp(self):
        # Every credential PUT revalidates what resolves; hermetic, so no vendor is asked.
        for name, verdict in (
            ('_validate_github_token', _gh_ok()),
            ('_validate_anthropic_key', _anthropic_ok()),
        ):
            patcher = patch(f'devtools.api.{name}', return_value=verdict)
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
            execution_mode=mode,
            model_access=access,
        )
        if mode == 'local' and self.HERE:
            attach_box(project, this_computer=True)
        return project

    def stuffed(self, project):
        """A token on the row by a road the API no longer offers: stored before the rule."""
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

    def c4(self, project):
        token, _ = RunnerToken.objects.get_or_create(project=project)
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )

    def on_a_box(self, project):
        """The shape whose model calls go through the proxy: assigned to a box, in a
        workspace that runs on boxes."""
        Workspace.objects.filter(pk=project.workspace_id).update(runs_on='box')
        project.workspace.refresh_from_db()
        return attach_box(project, work_kinds=['setup', 'tickets'])


@tag('desktop')
class TheChoiceIsStoredAtCreate(_Base):
    def create(self, **extra):
        return self.json('post', '/api/devtools/projects/', {'name': 'p', **extra})

    def test_a_new_cloud_project_is_on_an_api_key(self):
        resp = self.create(github_repo='octo/hello')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['model_access'], 'api_key')
        self.assertEqual(Project.objects.get(pk=resp.json()['id']).model_access, API_KEY)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # only the desktop creates a local project
    def test_a_new_local_project_with_no_folder_here_is_on_an_api_key(self):
        resp = self.create(execution_mode='local')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['model_access'], 'api_key')
        self.assertEqual(Project.objects.get(pk=resp.json()['id']).model_access, API_KEY)

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # only the desktop creates a local project
    def test_a_local_project_can_name_an_api_key_and_a_cloud_one_nothing_else(self):
        local = self.create(execution_mode='local', model_access='api_key')
        cloud = self.create(github_repo='octo/hello', model_access='subscription')
        self.assertEqual(local.json()['model_access'], 'api_key')
        self.assertEqual(cloud.status_code, 409, cloud.content)

    def test_an_unknown_choice_is_a_400_and_creates_nothing(self):
        resp = self.create(execution_mode='local', model_access='barter')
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

    def test_another_projects_runner_token_cannot_fetch_it(self):
        project = self.project()
        self.put_credentials(project, claude_oauth_token=TOKEN)
        other = self.project(access=SUBSCRIPTION)
        give_github(other, 'ghp_other')
        self.assertNotIn(TOKEN, self.c4(other).content.decode())


@tag('desktop')
class TheRunnerIsServedTheStoredChoice(_Base):
    """C4, for local/cloud x api_key/subscription."""

    def test_local_subscription_with_a_token_needs_nothing_else(self):
        project = self.project('local', SUBSCRIPTION)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        resp = self.c4(project)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('subscription', TOKEN))
        self.assertIsNone(body['anthropic_key'])
        self.assertIsNone(body['github_token'])
        self.assertEqual(resp['Cache-Control'], 'no-store')

    def test_local_subscription_with_no_token_and_nothing_else_is_a_404(self):
        self.assertEqual(self.c4(self.project('local', SUBSCRIPTION)).status_code, 404)

    def test_local_subscription_with_no_token_but_github_says_so_with_a_null(self):
        project = self.project('local', SUBSCRIPTION)
        give_github(project, 'ghp_x')
        body = self.c4(project).json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('subscription', None))
        self.assertEqual(body['github_token'], 'ghp_x')

    def test_local_api_key_is_served_the_key_and_never_a_stored_token(self):
        project = self.project('local', API_KEY)
        give_anthropic(project, KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        body = self.c4(project).json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('api_key', None))
        self.assertEqual(body['anthropic_key'], KEY)
        self.assertEqual(body['provider_keys'], {'anthropic': KEY})

    def test_local_api_key_with_only_a_token_stored_is_a_404(self):
        project = self.project('local', API_KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertEqual(self.c4(project).status_code, 404)

    def test_cloud_api_key_is_what_it_always_was(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        give_github(project, 'ghp_x')
        give_anthropic(project, KEY)
        self.assertEqual(
            self.c4(project).json(),
            {
                'github_token': 'ghp_x',
                'anthropic_key': KEY,
                'provider_keys': {'anthropic': KEY},
                'github_repo': 'octo/hello',
                'default_branch': 'main',
                'auth_mode': 'api_key',
                'oauth_token': None,
                'llm_base_urls': {},
                'endpoint': {},
                'codex_auth': '',
            },
        )

    def test_a_cloud_row_on_the_subscription_is_never_served_its_token(self):
        project = self.stuffed(self.project('cloud', SUBSCRIPTION, repo='octo/hello'))
        give_github(project, 'ghp_x')
        resp = self.c4(project)
        body = resp.json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('api_key', None))
        self.assertIsNone(body['anthropic_key'])
        self.assertNotIn(TOKEN, resp.content.decode())

    def test_a_cloud_row_on_the_subscription_is_served_its_api_key(self):
        project = self.project('cloud', SUBSCRIPTION, repo='octo/hello')
        give_github(project, 'ghp_x')
        give_anthropic(project, KEY)
        body = self.c4(project).json()
        self.assertEqual((body['auth_mode'], body['oauth_token']), ('api_key', None))
        self.assertEqual(body['anthropic_key'], KEY)


@override_settings(PUBLIC_APP_URL='https://varic.test')
class TheProxyNeverCarriesASubscription(_Base):
    MESSAGE = 'A cloud project uses an Anthropic API key.'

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

    @override_settings(BOX_RPC_TRANSPORT='inproc')  # only the desktop creates a local project
    def test_a_local_project_in_a_box_workspace_is_not_on_the_proxy(self):
        Workspace.objects.filter(pk=self.workspace.pk).update(runs_on='box')
        resp = self.json(
            'post', '/api/devtools/projects/', {'name': 'p', 'execution_mode': 'local'}
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(api._on_llm_proxy(Project.objects.get(pk=resp.json()['id'])))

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

    def test_a_runner_under_a_box_is_never_handed_a_stored_token(self):
        # Stored before the workspace cut over to its box; the refusal above could not
        # have caught it, so the fetch itself must.
        project = self.project('cloud', SUBSCRIPTION, repo='octo/hello')
        give_anthropic(project, KEY)
        self.stuffed(project)
        host = self.on_a_box(project)
        HostWork.objects.create(
            project=project,
            workspace_id=project.workspace_id,
            kind=HostWork.Kind.TICKETS,
            state=HostWork.State.RUNNING,
            host=host,
            claimed_at=timezone.now(),
            lease_expires_at=timezone.now() + timedelta(minutes=10),
        )
        resp = self.c4(project)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIsNone(body['oauth_token'])
        self.assertNotIn(TOKEN, resp.content.decode())
        self.assertTrue(body['anthropic_key'].startswith('vjt_'))
        self.assertTrue(body['llm_base_urls'])
        # 'subscription' here makes the runner drop the job token and skip the proxy.
        self.assertEqual(body['auth_mode'], 'api_key')

    def test_a_box_project_gets_no_model_credentials_before_any_unit_runs(self):
        # Cut over, nothing running yet: no job token to scope, so nothing is handed out --
        # neither the subscription nor the raw key (R435).
        project = self.project('cloud', SUBSCRIPTION, repo='octo/hello')
        give_github(project, 'ghp_x')
        give_anthropic(project, KEY)
        self.stuffed(project)
        self.on_a_box(project)
        resp = self.c4(project)
        self.assertEqual(resp.status_code, 409)
        self.assertNotIn(TOKEN, resp.content.decode())
        self.assertNotIn(KEY, resp.content.decode())

    def test_the_run_gate_asks_a_box_project_for_the_api_key_it_will_be_served(self):
        # The gate and the fetch share one rule: a stored token must not vouch for a run
        # that will be handed an API key.
        project = self.stuffed(self.project('cloud', SUBSCRIPTION, repo='octo/hello'))
        give_github(project, 'ghp_x')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.on_a_box(project)
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.put_credentials(project, anthropic_key=KEY)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))


@tag('desktop')
class TheRunGate(_Base):
    """`api._credentials_valid`: the claim and run gates' one answer."""

    def test_a_local_project_with_a_subscription_token_runs_without_github(self):
        project = self.project('local', SUBSCRIPTION)
        self.assertFalse(api._credentials_valid(project))
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))

    def test_a_stored_token_does_not_vouch_for_a_local_project_on_an_api_key(self):
        project = self.project('local', API_KEY)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))

    @override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False)
    def test_a_hosted_local_record_with_github_is_valid_as_before(self):
        project = mkproject(
            owner=self.user, name='twin', execution_mode='local', model_access=SUBSCRIPTION
        )
        give_github(project, 'ghp_x')
        self.assertTrue(api._credentials_valid(project))

    def test_a_cloud_row_on_the_subscription_needs_an_api_key_not_its_token(self):
        project = self.stuffed(self.project('cloud', SUBSCRIPTION, repo='octo/hello'))
        give_github(project, 'ghp_x')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))
        self.put_credentials(project, anthropic_key=KEY)
        self.assertTrue(api._credentials_valid(Project.objects.get(pk=project.pk)))

    def test_a_cloud_project_on_an_api_key_is_not_satisfied_by_a_token(self):
        project = self.stuffed(self.project('cloud', API_KEY, repo='octo/hello'))
        give_github(project, 'ghp_x')
        self.assertFalse(api._credentials_valid(Project.objects.get(pk=project.pk)))

    @override_settings(CREDENTIAL_RUN_GATE_ENFORCED=True)
    def test_the_enforced_claim_hands_such_a_project_its_ticket(self):
        from ..models import DevToolsTicket

        project = self.project('local', SUBSCRIPTION)
        DevToolsTicket.objects.create(
            id='T-MA1',
            project=project,
            owner=self.user,
            status='queued',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        token = RunnerToken.objects.create(project=project).token
        claim = lambda: self.client.get(  # noqa: E731
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {token}'
        )
        self.assertNotEqual(claim().status_code, 200)
        self.put_credentials(project, claude_oauth_token=TOKEN)
        resp = claim()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['execution_mode'], 'local')
