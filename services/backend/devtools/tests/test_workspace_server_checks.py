"""The workspace's own server passes Test server like a project's (D2 on the workspace scope).

A project with no server of its own dials its workspace's (`credresolve.server_for`), so the
gate that refuses an untested model on a project's server has to hold there too: a member tests
the workspace's saved server, the result lands on the workspace's connection, and only then does
a project of that workspace run the model. The save adopts a finished run, as a project's does.

    infra/scripts/backend_tests.sh devtools.tests.test_workspace_server_checks
"""

import json
import socket
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core.checks.fake_servers_harness import KEY, FakeServer, serving

from .. import endpoint_checks, vendor_route
from ..factories import mkproject, workspace_for
from ..models import EndpointCheckRun, WorkspaceCredential

_PRIMARY_KEY = Fernet.generate_key().decode()
SERVER = 'https://gpu-01.acme.example'
MODEL = 'qwen3:8b'
_PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]


@override_settings(CREDENTIAL_ENCRYPTION_KEY=_PRIMARY_KEY)
class TheWorkspacesServer(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('wsc_a', 'a@test.com', 'pw')
        self.ws = workspace_for(self.user)
        row = WorkspaceCredential.objects.create(workspace=self.ws)
        row.endpoint = {'base_url': SERVER, 'auth_token': KEY, 'models': [MODEL]}
        row.save()
        self.project = mkproject(name='P', github_repo='a/p', owner=self.user, workspace=self.ws)
        self.client.force_login(self.user)

    def _start(self, user=None, **body):
        client = self.client
        if user is not None:
            client = self.client_class()
            client.force_login(user)
        with mock.patch('core.background.submit'):
            return client.post(
                f'/api/devtools/workspaces/{self.ws.id}/endpoint/checks/',
                data=json.dumps({'base_url': '', 'token': '', 'model': MODEL, **body}),
                content_type='application/json',
            )

    def _execute(self, run_id):
        with mock.patch('socket.getaddrinfo', return_value=_PUBLIC), serving(FakeServer(key=KEY)):
            endpoint_checks.execute(run_id)

    def test_a_tested_model_lands_on_the_workspaces_connection(self):
        resp = self._start(stored=True)
        self.assertEqual(resp.status_code, 200, resp.content)
        run = EndpointCheckRun.objects.get(pk=resp.json()['run_id'])
        self.assertEqual((run.project, run.workspace), (None, self.ws))
        self._execute(str(run.pk))
        stored = WorkspaceCredential.objects.get(workspace=self.ws).endpoint
        self.assertEqual(stored['checks']['models'][MODEL]['verdict'], 'ready')

    def test_a_project_on_the_workspaces_server_runs_a_model_only_once_it_passed(self):
        refusal = vendor_route.untested(self.project, f'endpoint/{MODEL}')
        self.assertIn('Test server', refusal)
        run_id = self._start(stored=True).json()['run_id']
        self._execute(run_id)
        self.project.refresh_from_db()
        self.assertEqual(vendor_route.untested(self.project, f'endpoint/{MODEL}'), '')

    def test_someone_outside_the_workspace_cannot_test_it(self):
        stranger = User.objects.create_user('wsc_x', 'x@test.com', 'pw')
        workspace_for(stranger)
        self.assertIn(self._start(user=stranger, stored=True).status_code, (403, 404))
        self.assertFalse(EndpointCheckRun.objects.exists())

    def test_the_save_adopts_a_finished_run_and_refuses_without_one(self):
        put = lambda run_id: self.client.put(  # noqa: E731
            f'/api/devtools/workspaces/{self.ws.id}/endpoint/',
            data=json.dumps(
                {'base_url': SERVER, 'token': KEY, 'model': MODEL, 'check_run_id': run_id}
            ),  # fmt: skip
            content_type='application/json',
        )
        with mock.patch('socket.getaddrinfo', return_value=_PUBLIC):
            self.assertEqual(put('').status_code, 409)
        with mock.patch('core.background.submit'):
            started = self.client.post(
                '/api/devtools/endpoint/checks/',
                data=json.dumps({'base_url': SERVER, 'token': KEY, 'model': MODEL}),
                content_type='application/json',
            ).json()['run_id']
        self._execute(started)
        with mock.patch('socket.getaddrinfo', return_value=_PUBLIC):
            saved = put(started)
        self.assertEqual(saved.status_code, 200, saved.content)
        stored = WorkspaceCredential.objects.get(workspace=self.ws).endpoint
        self.assertEqual(stored['checks']['models'][MODEL]['verdict'], 'ready')
