"""On the desktop, MY harness for a hosted workspace (just me, kept here) runs work with none of
its own while it can run, ahead of the team's default; a project's own harness wins over both.
Hosted keeps the workspace's own default and has no such thing.

    infra/scripts/backend_tests.sh devtools.tests.test_my_harness
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import api, team_link
from ..factories import builtin_harness, mkproject, workspace_for
from ..harness import resolve
from ..models import DevToolsHarness, WorkspaceCredential
from ..team_pass import harness_row

PASS = 'vmp_' + 'h' * 40
READY = {'v': 2, 'models': {'q': {'verdict': 'ready'}}}


def push(harness, vendors=('anthropic',)):
    team_link.push({'id': 7, 'name': 'Acme'}, {
        'token': PASS, 'prefix': PASS[:12], 'vendors': list(vendors),
        'base_urls': {v: f'https://varic.example/llm/{v}' for v in vendors},
        'expires_at': timezone.now() + timedelta(hours=12), 'harness': harness,
    }, '')  # fmt: skip


@tag('desktop')
@override_settings(VARIC_HOST_TOKEN='h' * 64)
class OnThisComputer(TestCase):
    def setUp(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)
        self.team = harness_row(builtin_harness('claude'))
        push(self.team)
        self.mine = DevToolsHarness.objects.create(
            id='zz-mine', name='Mine', owner=self.user, worker_model='endpoint/q', review_model='endpoint/q'
        )  # fmt: skip
        self.url = f'/api/devtools/workspaces/{self.ws.id}/my-harness/'

    def serve(self, checks):
        row = WorkspaceCredential.of(self.ws, create=True)
        row.endpoint = {
            'base_url': 'http://gpu-01:8000',
            'auth_token': 'k',
            'models': ['q'],
            'checks': checks,
        }
        row.save()

    def test_with_none_of_mine_the_team_default_runs(self):
        self.assertEqual(resolve.workspace_default(None, self.ws)['id'], 'claude')
        self.assertEqual(self.client.get(self.url).json(), {
            'mine': None, 'team': {'id': 'claude', 'name': self.team['name'], 'runnable': True}, 'in_use': 'team'})  # fmt: skip

    def test_mine_wins_while_it_can_run_and_the_team_runs_when_it_cannot(self):
        self.serve(READY)
        r = self.client.put(self.url, {'harness_id': 'zz-mine'}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['in_use'], 'mine')
        self.assertEqual(resolve.workspace_default(None, self.ws)['id'], 'zz-mine')
        # Its model no longer passes Test server here: the team's default runs instead.
        self.serve({'v': 2, 'models': {}})
        self.assertEqual(resolve.workspace_default(None, self.ws)['id'], 'claude')
        self.assertEqual(self.client.get(self.url).json()['in_use'], 'team')

    def test_in_use_is_what_the_resolution_runs_even_when_neither_can_run_now(self):
        push(self.team, vendors=('openai',))  # the team's Claude harness, no Claude key: can't run
        self.client.put(
            self.url, {'harness_id': 'zz-mine'}, content_type='application/json'
        )  # untested
        body = self.client.get(self.url).json()
        self.assertEqual((body['mine']['runnable'], body['team']['runnable']), (False, False))
        self.assertEqual(resolve.workspace_default(None, self.ws)['id'], 'claude')
        self.assertEqual(body['in_use'], 'team', 'the one the resolution runs, refusal and all')

    def test_a_team_harness_on_a_gateways_models_runs_on_the_pass_and_not_without(self):
        model = 'openrouter/meta-llama/llama-4-maverick'
        ours = {'id': 'f' * 32, 'name': 'Ours', 'worker_model': model, 'review_model': model,
                'agent_models': {'bughunter': model}}  # fmt: skip
        push(ours, vendors=('openrouter',))
        self.assertEqual(resolve.workspace_default(None, self.ws)['worker_model'], model)
        self.assertTrue(resolve.runnable(ours, None, self.ws))
        self.assertEqual(self.client.get(self.url).json()['team'],
                         {'id': 'f' * 32, 'name': 'Ours', 'runnable': True})  # fmt: skip
        push(ours, vendors=('anthropic',))  # the team no longer holds the gateway's key
        self.assertFalse(resolve.runnable(ours, None, self.ws))

    def test_removing_mine_falls_back_to_the_team(self):
        self.serve(READY)
        self.client.put(self.url, {'harness_id': 'zz-mine'}, content_type='application/json')
        self.assertEqual(self.client.delete(self.url).json()['mine'], None)
        self.assertEqual(resolve.workspace_default(None, self.ws)['id'], 'claude')

    def test_a_projects_own_harness_wins_over_mine_and_the_teams(self):
        self.serve(READY)
        self.client.put(self.url, {'harness_id': 'zz-mine'}, content_type='application/json')
        project = mkproject(owner=self.user, name='P', execution_mode='local', cloud_workspace_id=7)
        project.ai_source = 'workspace'  # it runs on the workspace's accounts: mine are among them
        project.harness = None  # and has chosen no harness of its own
        project.save(update_fields=['ai_source', 'harness'])
        self.assertEqual(
            api._harness_config(project)['name'], 'Mine', 'no harness of its own: mine'
        )
        project.harness = builtin_harness('codex')
        project.save(update_fields=['harness'])
        self.assertEqual(api._harness_config(project)['name'], builtin_harness('codex').name)

    def test_mine_is_this_hosted_workspaces_alone(self):
        self.serve(READY)
        self.client.put(self.url, {'harness_id': 'zz-mine'}, content_type='application/json')
        team_link.push({'id': 8, 'name': 'Beta'}, None, 'offline')
        self.assertEqual(resolve.mine(self.ws), {}, 'Beta never runs on Acme’s choice')

    def test_only_a_visible_harness_may_be_mine(self):
        other = User.objects.create_user('o', 'o@example.com', 'pw')
        DevToolsHarness.objects.create(
            id='zz-theirs',
            name='T',
            owner=other,
            worker_model='endpoint/q',
            review_model='endpoint/q',
        )
        r = self.client.put(self.url, {'harness_id': 'zz-theirs'}, content_type='application/json')
        self.assertEqual(r.status_code, 404)


class OnHosted(TestCase):
    def test_hosted_has_no_harness_of_ones_own(self):
        user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(user)
        ws = workspace_for(user)
        self.assertEqual(
            self.client.get(f'/api/devtools/workspaces/{ws.id}/my-harness/').status_code, 404
        )
        ws.harness = builtin_harness('codex')
        ws.save(update_fields=['harness'])
        self.assertEqual(
            resolve.workspace_default(None, ws)['id'],
            'codex',
            'the workspace’s own default, as before',
        )
