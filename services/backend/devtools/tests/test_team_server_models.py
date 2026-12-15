"""The team's model server, beside this computer's: both servers' models are pickable, and a
model only the team's serves runs there, through the hosted proxy on the team pass.

Hosted puts the team server's listing (its models and Test results, never its address or key)
on the pass it mints; the desktop lists and gates the team's models from it.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_team_server_models
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import team_link, team_pass, vendor_route
from ..credresolve import ANY_MODEL, server_for, servers_for
from ..factories import mkproject, workspace_for
from ..models import ProjectCredential, WorkspaceCredential

PASS = 'vmp_' + 't' * 40
PROXY = 'https://varic.example/llm'
READY = {'v': 2, 'models': {'team-m': {'verdict': 'ready'}, 'mine-m': {'verdict': 'ready'}}}


def push(server):
    team_link.push({'id': 7, 'name': 'Acme'}, {
        'token': PASS, 'prefix': PASS[:12], 'vendors': ['endpoint'],
        'base_urls': {'endpoint': f'{PROXY}/endpoint'},
        'expires_at': timezone.now() + timedelta(hours=12), 'server': server,
    }, '')  # fmt: skip


@tag('desktop')
# A local project lives on the desktop app's own backend (inproc): only there is it dialled as local.
@override_settings(VARIC_HOST_TOKEN='h' * 64, BOX_RPC_TRANSPORT='inproc')
class BothServers(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(
            owner=self.user, name='Mine', execution_mode='local', cloud_workspace_id=7
        )
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.endpoint = {'base_url': 'http://gpu-01:8000', 'auth_token': 'mine-key', 'models': ['mine-m', 'shared'],
                         'checks': READY}  # fmt: skip
        cred.save()
        push({'models': ['team-m', 'shared'], 'checks': READY})

    def test_a_model_runs_on_the_first_server_that_serves_it(self):
        self.assertEqual(
            server_for(self.project, model=ANY_MODEL)['base_url'], 'http://gpu-01:8000'
        )
        self.assertEqual(server_for(self.project, model='shared')['base_url'], 'http://gpu-01:8000')
        team = server_for(self.project, model='team-m')
        self.assertEqual((team['base_url'], team['auth_token']), (f'{PROXY}/endpoint', PASS))
        self.assertEqual(
            vendor_route.connection(self.project, 'endpoint/team-m')['base_url'],
            f'{PROXY}/endpoint',
        )
        self.assertEqual(vendor_route.untested(self.project, 'endpoint/team-m'), '')
        self.assertEqual(len(servers_for(self.project)), 2)

    def test_a_model_both_serve_runs_where_it_passed_test_server(self):
        # Mine lists `shared` untested; the team's passed it: it runs on the team's.
        push({'models': ['team-m', 'shared'],
              'checks': {'v': 2, 'models': {'shared': {'verdict': 'ready'}}}})  # fmt: skip
        self.assertEqual(server_for(self.project, model='shared')['base_url'], f'{PROXY}/endpoint')
        self.assertEqual(server_for(self.project, model='endpoint/shared')['auth_token'], PASS)

    def test_every_caller_names_the_model_it_resolves_for(self):
        import inspect

        from .. import vendor_route as vr

        for fn in (server_for, vr.served):
            param = inspect.signature(fn).parameters['model']
            self.assertIs(
                param.default, inspect.Parameter.empty, f'{fn.__name__}: model is required'
            )

    def test_a_run_reaches_the_server_its_models_are_on_and_refuses_two(self):
        from unittest import mock

        from ninja.errors import HttpError

        from .. import runner_endpoint

        with mock.patch.object(runner_endpoint, '_models', return_value=['endpoint/team-m']):
            out = runner_endpoint.for_runner(self.project)
        self.assertTrue(out['base_url'].startswith(f'{PROXY}/endpoint'), out)
        self.assertEqual(out['token'], PASS)
        both = ['endpoint/mine-m', 'endpoint/team-m']
        with mock.patch.object(runner_endpoint, '_models', return_value=both):
            with self.assertRaises(HttpError) as refused:
                runner_endpoint.for_runner(self.project)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertIn('two different servers', str(refused.exception))

    def test_a_harness_on_two_servers_is_refused_before_any_run(self):
        from .. import api
        from ..models import DevToolsHarness
        from ..runner_endpoint import SPLIT

        def on(worker, review):
            self.project.harness = DevToolsHarness.objects.create(
                id=f'zz-{worker}-{review}', name='zz', owner=self.user,
                worker_model=f'endpoint/{worker}', review_model=f'endpoint/{review}',
            )  # fmt: skip
            self.project.save(update_fields=['harness'])
            return api._ticket_refusal(self.project)

        self.assertEqual(on('mine-m', 'team-m'), SPLIT)
        self.assertEqual(on('team-m', 'team-m'), '')
        self.assertEqual(on('mine-m', 'shared'), '')

    def _harness(self, model):
        from ..models import DevToolsHarness

        self.project.harness = DevToolsHarness.objects.create(
            id=f'zz-{model}', name=model, owner=self.user,
            worker_model=f'endpoint/{model}', review_model=f'endpoint/{model}')  # fmt: skip
        self.project.save()

    def test_a_model_only_the_team_serves_passes_the_credential_gate_where_it_passed(self):
        from ..api import core_harness

        self._harness('team-m')
        self.assertTrue(core_harness._endpoint_ready(self.project))
        push({'models': ['team-m'], 'checks': {'v': 2, 'models': {}}})
        self.assertFalse(core_harness._endpoint_ready(self.project), 'the team never passed it')

    def test_a_review_judges_tools_on_the_server_the_turn_runs_on(self):
        from types import SimpleNamespace
        from unittest import mock

        from .. import chat_review, chat_vendor_rounds

        push({'models': ['team-m'], 'checks': READY, 'tool_support': 'no-tools'})
        self.assertFalse(
            chat_vendor_rounds.can_tool(self.project, 'endpoint', model='endpoint/team-m')
        )
        self.assertTrue(
            chat_vendor_rounds.can_tool(self.project, 'endpoint', model='endpoint/mine-m')
        )
        with (
            mock.patch.object(chat_review, '_stream_of', return_value=object()),
            mock.patch.object(
                chat_review.stream_diff,
                'summary',
                return_value={'state': 'ready', 'files': [], 'head_sha': 'abc'},
            ),
            mock.patch.object(chat_review, '_injected_block', return_value='diff'),
        ):
            data = SimpleNamespace(model='')  # a default turn: the model it runs is resolved first
            review = chat_review.arm(self.project, 'review', data, 'endpoint', 'endpoint/team-m')
        self.assertTrue(review.injected, 'no tools there, so the diff rides in the prompt')

    def test_agents_and_defaults_see_both_servers(self):
        from types import SimpleNamespace

        from .. import agents_login
        from ..api import chat_modes
        from ..harness import resolve

        ctx = SimpleNamespace(project=self.project, workspace=None, agent=None)
        self.assertEqual(sorted(agents_login.tested(ctx)), ['mine-m', 'team-m'])
        self.assertEqual(agents_login._server(ctx, 'team-m')['base_url'], f'{PROXY}/endpoint')
        candidates = chat_modes._default_candidates(self.project, 'endpoint')
        self.assertEqual(sorted(candidates), ['endpoint/mine-m', 'endpoint/team-m'])
        self.assertEqual(resolve.server_model(self.project), 'endpoint/mine-m')

    def test_the_picker_lists_both_servers_models_once_each(self):
        r = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
        self.assertEqual(r.status_code, 200, r.content)
        rows = sorted(
            (m['id'], m['source'], 'untested' in m['capabilities'])
            for m in r.json()['models']
            if m['id'].startswith('endpoint/')
        )
        # Each server's own rows and statuses: `shared` is listed by both, untested on each.
        self.assertEqual(rows, [
            ('endpoint/mine-m', '', False), ('endpoint/shared', '', True),
            ('endpoint/shared', 'team', True), ('endpoint/team-m', 'team', False),
        ])  # fmt: skip
        # Passed on the team's only: the team's row is pickable, mine is not.
        push({'models': ['team-m', 'shared'],
              'checks': {'v': 2, 'models': {'shared': {'verdict': 'ready'}}}})  # fmt: skip
        r = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
        shared = {m['source']: 'untested' in m['capabilities'] for m in r.json()['models']
                  if m['id'] == 'endpoint/shared'}  # fmt: skip
        self.assertEqual(shared, {'': True, 'team': False})

    def test_with_no_server_of_its_own_the_team_listing_is_the_server(self):
        ProjectCredential.objects.filter(project=self.project).delete()
        self.project.refresh_from_db()
        self.assertEqual(server_for(self.project, model=ANY_MODEL)['models'], ['team-m', 'shared'])
        self.assertEqual(len(servers_for(self.project)), 1)


@override_settings(BOX_RPC_TRANSPORT='redis', PUBLIC_APP_URL='https://varic.test')
class HostedPassCarriesTheListing(TestCase):
    def test_the_pass_names_the_team_servers_models_never_its_address_or_key(self):
        user = User.objects.create_user('me', 'me@example.com', 'pw')
        ws = workspace_for(user)
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=ws)
        row.endpoint = {'base_url': 'https://llm.acme.com', 'auth_token': 'team-secret', 'models': ['team-m'],
                        'checks': READY}  # fmt: skip
        row.save()
        body = team_pass.mint(user, ws)
        self.assertEqual((body['server']['models'], body['server']['checks']), (['team-m'], READY))
        self.assertLessEqual(set(body['server']), {*team_pass.LISTING, 'fingerprint'})
        self.assertNotIn('team-secret', str(body))
        self.assertNotIn('llm.acme.com', str(body['server']))
        # ONE fingerprint: the pass's and a read of the server's agree until the listing moves.
        self.client.force_login(user)
        read = lambda: self.client.get(f'/api/devtools/workspaces/{ws.id}/endpoint/').json()[
            'listing'
        ]  # noqa: E731
        self.assertEqual(read(), body['server']['fingerprint'])
        row.endpoint = {**row.endpoint, 'checks': {'v': 2, 'models': {}}}
        row.save()
        self.assertNotEqual(read(), body['server']['fingerprint'])


@tag('desktop')
@override_settings(VARIC_HOST_TOKEN='h' * 64)
class ProjectOwnKeysOnly(TestCase):
    def test_a_projects_own_keys_never_show_the_team_pass(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(user)
        project = mkproject(owner=user, name='Mine', execution_mode='local', cloud_workspace_id=7)
        team_link.push({'id': 7, 'name': 'Acme'}, {
            'token': PASS, 'prefix': PASS[:12], 'vendors': ['anthropic'], 'base_urls': {'anthropic': f'{PROXY}/anthropic'},
            'expires_at': timezone.now() + timedelta(hours=12),
        }, '')  # fmt: skip
        body = self.client.get(f'/api/devtools/projects/{project.id}/credentials/').json()
        self.assertEqual(body['key_tails'], {}, 'the team pass is not this project’s key')


class WorkspaceHarnessPicker(TestCase):
    def test_the_workspace_list_names_its_servers_models_only_when_asked_for_it(self):
        user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(user)
        ws = workspace_for(user)
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=ws)
        row.endpoint = {
            'base_url': 'http://gpu-01:8000',
            'auth_token': 'k',
            'models': ['mine-m'],
            'checks': READY,
        }
        row.save()

        def server_rows(qs):
            body = self.client.get(f'/api/devtools/harnesses/{qs}').json()
            return [m['id'] for m in body['models'] if m['id'].startswith('endpoint/')]

        self.assertEqual(server_rows(f'?workspace_id={ws.id}'), ['endpoint/mine-m'])
        self.assertEqual(
            server_rows(''), [], 'no scope named, no server: why the picker must name it'
        )
