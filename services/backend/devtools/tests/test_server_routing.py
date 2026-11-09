"""Which server a model runs on, and who may be handed its key. Every connected server, in the
order it is tried (the project's own, its workspace's, the team's: `servers_for`), and ONE rule
picks the one a model runs on (`pick_server`). Hosted with no box unit, only the project's own
server ever reaches a runner: there the workspace's server is the team's, and a team key never
leaves the server.

    infra/scripts/backend_tests.sh devtools.tests.test_server_routing
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from .. import runner_endpoint
from ..api import runner_jobs
from ..credresolve import pick_server, servers_for
from ..factories import mkproject, workspace_for
from ..models import DevToolsHarness, ProjectCredential, RunnerToken, WorkspaceCredential

TEAM_KEY = 'team-server-key-0123456789'
OWN_KEY = 'own-server-key-0123456789'
READY = {'v': 2, 'models': {'llama3': {'verdict': 'ready'}}}


@override_settings(VARIC_HOST_TOKEN='')
class HostedNoBoxUnit(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('m', 'm@example.com', 'pw')
        self.ws = workspace_for(self.user)
        row = WorkspaceCredential.of(self.ws, create=True)
        row.endpoint = {
            'base_url': 'https://team.example',
            'auth_token': TEAM_KEY,
            'models': ['llama3'],
            'checks': READY,
        }
        row.save()
        self.project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        # Its own server lists the model too, untested: the workspace's is where it passed.
        cred.endpoint = {
            'base_url': 'https://own.example',
            'auth_token': OWN_KEY,
            'models': ['llama3'],
        }
        cred.save()
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-l',
            name='L',
            owner=self.user,
            worker_model='endpoint/llama3',
            review_model='endpoint/llama3',
        )
        self.project.save()
        self.project.refresh_from_db()  # fmt: skip

    def test_every_server_in_the_order_it_is_tried_and_one_rule_picks(self):
        listed = servers_for(self.project)
        self.assertEqual([(s['base_url'], whose) for s, whose in listed],
                         [('https://own.example', 'project'), ('https://team.example', 'workspace')])  # fmt: skip
        self.assertEqual(
            pick_server([s for s, _ in listed], 'endpoint/llama3')['base_url'],
            'https://team.example',
        )
        self.assertEqual(
            [s['base_url'] for s, _ in servers_for(self.project, own_only=True)],
            ['https://own.example'],
        )

    def test_a_runner_is_never_handed_the_workspaces_server_key(self):
        self.assertEqual(runner_endpoint.for_runner(self.project, own_only=True), {})
        token = RunnerToken.objects.create(project=self.project)
        got = self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )
        self.assertNotIn(TEAM_KEY, got.content.decode())

    def test_a_key_a_runner_may_be_handed_is_redacted_whichever_server_it_is(self):
        secrets = runner_jobs._project_secrets(self.project)
        self.assertIn(TEAM_KEY, secrets)
        self.assertIn(OWN_KEY, secrets)
        self.assertNotIn(
            TEAM_KEY, runner_jobs._redact_error_secrets(f'401 for {TEAM_KEY}', self.project)
        )


@override_settings(VARIC_HOST_TOKEN='h' * 64)
class WithAJobScopedRelay(HostedNoBoxUnit):
    def test_a_runner_is_never_handed_the_workspaces_server_key(self):
        # Not own-only: the model runs where it passed Test server.
        with mock.patch('devtools.vendor_route.provider_target.resolve',
                        side_effect=lambda p, k, **c: (c['base_url'], c['token'])):  # fmt: skip
            out = runner_endpoint.for_runner(self.project)
        self.assertEqual(out['token'], TEAM_KEY)
