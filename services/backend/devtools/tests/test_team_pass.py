"""A member's team pass: how local work on the desktop spends a team key it never sees.

`POST /workspaces/{id}/team-pass/` mints a `vmp_…` bearer good only at Varic's `/llm/`
proxy, for the providers the workspace holds a TEAM key or model server for. It names no
project: hosted never learns of local projects. `DELETE` revokes all of the caller's passes.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_team_pass
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core import ANTHROPIC

from .. import llm_tokens, team_pass
from ..credresolve import write_secret
from ..factories import workspace_for
from ..models import JobLlmToken, WorkspaceCredential


@override_settings(BOX_RPC_TRANSPORT='redis', PUBLIC_APP_URL='https://varic.test')
class TeamPassTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.ws = workspace_for(self.user)
        write_secret(None, ANTHROPIC, 'sk-ant-team', workspace=self.ws, owner=self.user)
        row, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
        row.extra_provider_keys = {'google': 'g-team'}
        row.save()

    def url(self, ws=None):
        return f'/api/devtools/workspaces/{(ws or self.ws).id}/team-pass/'

    def mint(self):
        return self.client.post(self.url())

    def test_a_member_gets_a_pass_for_the_team_vendors_and_no_project(self):
        r = self.mint()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.headers['Cache-Control'], 'no-store')
        body = r.json()
        self.assertTrue(body['token'].startswith('vmp_'))
        self.assertEqual(body['prefix'], body['token'][:12])
        self.assertEqual(body['vendors'], ['anthropic', 'google'])
        self.assertEqual(
            body['base_urls'],
            {
                'anthropic': 'https://varic.test/llm/anthropic',
                'google': 'https://varic.test/llm/google/v1beta',
            },
        )
        self.assertEqual(body['workspace'], {'id': self.ws.id, 'name': self.ws.name})
        self.assertEqual(body['spend_cap_usd'], '25')
        # Two addresses chat lists and reads the team's projects at -- never a project.
        self.assertEqual(
            body.pop('projects'),
            {
                'list_url': 'https://varic.test/llm/projects',
                'read_url': 'https://varic.test/llm/project/read',
            },
        )
        self.assertNotIn('project', json.dumps(body))
        row = JobLlmToken.objects.get()
        self.assertEqual(
            (row.kind, row.user_id, row.workspace_id), ('member', self.user.id, self.ws.id)
        )
        self.assertIsNone(row.project_id)
        self.assertIsNone(row.host_work_id)
        self.assertEqual(llm_tokens.resolve(body['token']), row)

    def test_a_team_model_server_is_carried_as_endpoint(self):
        row = WorkspaceCredential.objects.get(workspace=self.ws)
        row.endpoint = {'base_url': 'https://models.acme.test', 'auth_token': 't'}
        row.save()
        self.assertIn('endpoint', self.mint().json()['vendors'])

    def test_a_non_member_gets_403_and_no_pass(self):
        other = workspace_for(User.objects.create_user('o', 'o@example.com', 'pw'))
        r = self.client.post(self.url(other))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(JobLlmToken.objects.exists())

    def test_a_third_mint_revokes_the_oldest(self):
        first, second, third = (self.mint().json()['token'] for _ in range(3))
        self.assertIsNone(llm_tokens.resolve(first))
        self.assertIsNotNone(llm_tokens.resolve(second))
        self.assertIsNotNone(llm_tokens.resolve(third))

    def test_too_many_mints_in_an_hour_is_429(self):
        for _ in range(team_pass.MINTS_PER_HOUR):
            self.assertEqual(self.mint().status_code, 200)
        self.assertEqual(self.mint().status_code, 429)

    def test_delete_revokes_every_pass_of_the_caller(self):
        tokens = [self.mint().json()['token'] for _ in range(2)]
        self.assertEqual(self.client.delete(self.url()).status_code, 200)
        self.assertEqual([llm_tokens.resolve(t) for t in tokens], [None, None])

    def test_the_desktop_profile_has_no_team_pass(self):
        with override_settings(BOX_RPC_TRANSPORT='inproc'):
            self.assertEqual(self.mint().status_code, 404)
            self.assertEqual(self.client.delete(self.url()).status_code, 404)
        self.assertFalse(JobLlmToken.objects.exists())
