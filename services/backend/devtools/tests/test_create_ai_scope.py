"""An AI connected while creating a project is the workspace's by default; "This project only"
keeps it on the project (R616). The wizard writes the workspace's keys and server through the
workspace routes, so the workspace chat finds them; an AI kept on a project is named by the
workspace chat's refusal instead of "nothing connected" -- by the registry's label, never a
vendor name in the code.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_create_ai_scope
    infra/scripts/backend_tests.sh devtools.tests.test_create_ai_scope
"""

import json
import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag
from ninja.errors import HttpError

from llm_core.providers.tests.vendor_stub_harness import VendorStub

from .. import chat_workspace, local_box, providers, workspace_keys
from ..api.chat_modes import no_ai
from ..credresolve import ai_source, holds_any_ai, holds_own, project_holding_ai
from ..factories import mkproject, repos_listed, workspace_for
from ..models import Project, ProjectCredential, WorkspaceCredential
from .test_chat_all_models import SERVED, shipped

READY = {'v': 2, 'models': {'stub-model': {'verdict': 'ready'}}}


@tag('desktop')
class _Scope(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('scope', 'scope@example.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        env = patch.dict(os.environ, {'ANTHROPIC_API_KEY': ''})
        env.start()
        self.addCleanup(env.stop)
        self.pin_plane(False)

    def pin_plane(self, here: bool):
        """Hosted and desktop differ in wording and in which servers may be dialled; each test
        says which plane it stands on rather than inheriting the lane's."""
        pinned = patch.object(local_box, 'on_this_computer', return_value=here)
        pinned.start()
        self.addCleanup(pinned.stop)

    def put_project_keys(self, project, **keys):
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            res = self.client.put(
                f'/api/devtools/projects/{project.id}/credentials/',
                data=json.dumps({'provider_keys': keys}),
                content_type='application/json',
            )
        self.assertEqual(res.status_code, 200, res.content)


class TheWorkspaceGetsTheAi(_Scope):
    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_the_server_and_ai_saved_for_the_workspace_are_what_the_workspace_chat_runs(self):
        # What the wizard writes on "The whole workspace": the server on the workspace's
        # connection (PUT /workspaces/{id}/endpoint/) and the chosen AI as its model. On this
        # computer: only the desktop plane dials a server on its own ports.
        self.pin_plane(True)
        project = mkproject(name='Wiz', owner=self.user, github_repo='o/wiz', model='')
        with VendorStub() as stub, shipped():
            row, _ = WorkspaceCredential.objects.get_or_create(workspace=self.ws)
            row.endpoint = {'base_url': stub.url, 'auth_token': 't', 'models': ['stub-model'],
                            'checks': READY}  # fmt: skip
            row.save()
            res = self.client.patch(
                f'/api/devtools/workspaces/{self.ws.id}/',
                data=json.dumps({'model': SERVED}),
                content_type='application/json',
            )
            self.assertEqual(res.status_code, 200, res.content)
            self.ws.refresh_from_db()
            self.assertEqual(chat_workspace.resolve_model('', self.ws), SERVED)
        self.assertTrue(holds_any_ai(None, workspace=self.ws))
        # The project stays on the workspace's AI: nothing of its own was written.
        self.assertFalse(holds_own(project))
        self.assertEqual(ai_source(project), 'workspace')

    def test_a_key_saved_for_the_workspace_is_held_by_the_workspace_not_the_project(self):
        project = mkproject(name='Wiz', owner=self.user, github_repo='o/wiz')
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            res = self.client.put(
                f'/api/devtools/workspaces/{self.ws.id}/ai-keys/',
                data=json.dumps({'provider': 'openai', 'key': 'sk-oai-ws'}),
                content_type='application/json',
            )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(holds_any_ai(None, workspace=self.ws))
        self.assertFalse(holds_own(project))
        self.assertIsNone(project_holding_ai(self.ws))


class TheProjectKeepsTheAi(_Scope):
    def test_this_project_only_is_todays_path_and_the_workspace_holds_nothing(self):
        project = mkproject(name='Mine', owner=self.user, github_repo='o/mine')
        self.put_project_keys(project, openai='sk-oai-mine')
        project.refresh_from_db()
        self.assertEqual(ai_source(project), 'own')
        self.assertTrue(holds_own(project))
        self.assertFalse(holds_any_ai(None, workspace=self.ws))
        self.assertEqual(workspace_keys.out(self.user, self.ws)['keys'], [])

    def test_the_workspace_chat_names_the_project_holding_the_ai(self):
        project = mkproject(name='Mine', owner=self.user, github_repo='o/mine')
        self.put_project_keys(project, openai='sk-oai-mine')
        found = project_holding_ai(self.ws)
        self.assertEqual(found, (project, 'openai'))
        with self.assertRaises(HttpError) as caught:
            chat_workspace.resolve_model('', self.ws)
        said = str(caught.exception)
        self.assertEqual(said, no_ai(elsewhere=(project.name, 'openai')))
        self.assertIn(f'{providers.label("openai")} is connected to project Mine only', said)
        self.assertIn('Workspace settings → AI providers', said)
        self.assertNotIn('Anthropic', said)

    def test_nothing_held_anywhere_still_reads_nothing_connected(self):
        mkproject(name='Bare', owner=self.user, github_repo='o/bare')
        self.assertIsNone(project_holding_ai(self.ws))
        with self.assertRaises(HttpError) as caught:
            chat_workspace.resolve_model('', self.ws)
        self.assertEqual(str(caught.exception), no_ai())

    def test_a_workspace_holding_a_key_but_no_choice_keeps_r577s_wording(self):
        project = mkproject(name='Mine', owner=self.user, github_repo='o/mine')
        self.put_project_keys(project, openai='sk-oai-mine')
        with patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            workspace_keys.save(self.user, self.ws, 'google', 'AIza-ws')
        with self.assertRaises(HttpError) as caught:
            chat_workspace.resolve_model('', self.ws)
        self.assertEqual(str(caught.exception), no_ai(held=True))

    def test_a_deleted_project_is_not_named(self):
        project = mkproject(name='Gone', owner=self.user, github_repo='o/gone')
        cred = ProjectCredential.objects.create(project=project)
        cred.extra_provider_keys = {'openai': 'sk-oai-gone'}
        cred.save()
        type(project).objects.filter(pk=project.pk).update(deleted_at='2026-01-01T00:00:00Z')
        self.assertIsNone(project_holding_ai(self.ws))


class AGatewayModelBuildsTheProject(_Scope):
    """A workspace holding ONLY a gateway's key creates a project on a model typed for it, and
    the project runs on it -- no other vendor's key anywhere."""

    GATEWAY = next(p['id'] for p in providers.REGISTRY if p.get('live_models'))
    MODEL = f'{GATEWAY}/meta-llama/llama-4-maverick'

    def setUp(self):
        super().setUp()
        repos_listed(self)
        with patch.object(workspace_keys.vendor_keys, 'check', return_value={'ok': True}):
            workspace_keys.save(self.user, self.ws, self.GATEWAY, 'sk-or-v1-only')

    def project_on(self, model):
        res = self.client.post(
            '/api/devtools/projects/',
            data=json.dumps({'name': 'Gw', 'github_repo': 'o/gw', 'model': model}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        return Project.objects.get(pk=res.json()['id'])

    def test_the_project_runs_on_the_typed_model_with_only_that_key(self):
        from ..credresolve import held_providers

        project = self.project_on(self.MODEL)
        self.assertEqual(project.model, self.MODEL)
        keys = workspace_keys.out(self.user, self.ws)['keys']
        self.assertEqual([k['provider'] for k in keys], [self.GATEWAY])
        self.assertIn(self.GATEWAY, held_providers(project))

    def test_without_the_key_the_same_model_does_not_run(self):
        from ..credresolve import held_providers

        project = self.project_on(self.MODEL)
        workspace_keys.remove(self.user, self.ws, self.GATEWAY)
        self.assertNotIn(self.GATEWAY, held_providers(project))

    def test_the_workspace_takes_the_typed_model_on_either_plane(self):
        from ..credresolve import held_providers

        for here in (False, True):
            with self.subTest(here=here):
                self.pin_plane(here)
                res = self.client.patch(
                    f'/api/devtools/workspaces/{self.ws.id}/',
                    data=json.dumps({'model': self.MODEL}),
                    content_type='application/json',
                )
                self.assertEqual(res.status_code, 200, res.content)
                self.ws.refresh_from_db()
                self.assertEqual(self.ws.model, self.MODEL)
                self.assertIn(self.GATEWAY, held_providers(None, workspace=self.ws))
