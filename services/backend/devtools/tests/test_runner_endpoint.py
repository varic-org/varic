"""A ticket or scan on the project's own server (R?): the runner is handed the server as pi
dials it on the wire the connect found -- or, under a box, Varic's relay and a job token, never
the server's address or key (R435).

Run: infra/scripts/backend_tests.sh devtools.tests.test_runner_endpoint
"""

import socket
from unittest import mock

from django.test import override_settings

from devtools.models import DevToolsHarness, JobLlmToken, ProjectCredential

from . import test_llm_tokens as base

OWN = 'endpoint/qwen3:8b'


class RunnerOnOwnServerTest(base.TokenServingTestCase):
    def setUp(self):
        super().setUp()
        dns = mock.patch.object(
            socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.216.34', 443))]
        )
        dns.start()
        self.addCleanup(dns.stop)
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-own', name='zz', owner=self.project.owner, worker_model=OWN, review_model=OWN
        )
        self.project.save(update_fields=['harness'])
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.endpoint = {
            'base_url': 'https://gpu.acme.example',
            'auth_token': 'zz-server-key',
            'compat': {'wire': 'messages', 'models': {'qwen3:8b': {'window': 16384}}},
        }
        cred.save()
        self.on(base.Workspace.RunsOn.FLEET)

    def on(self, runs_on):
        base.Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on=runs_on)

    def test_a_runner_is_handed_the_server_as_pi_dials_it(self):
        body = self.runner_creds().json()
        self.assertEqual(
            body['endpoint'],
            {
                'base_url': 'https://gpu.acme.example',
                'token': 'zz-server-key',
                'wire': 'messages',
                'windows': {'qwen3:8b': 16384},
                'execution_mode': self.project.execution_mode,
            },
        )

    def test_a_server_never_hands_a_runner_the_local_plane(self):
        """A row saying `local` on a server (not the user's machine) is judged as cloud, so
        the runner refuses private addresses there instead of dialling them."""
        type(self.project).objects.filter(pk=self.project.pk).update(execution_mode='local')
        body = self.runner_creds().json()
        self.assertEqual(body['endpoint']['execution_mode'], 'cloud')

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_on_the_users_own_machine_a_local_project_stays_local(self):
        type(self.project).objects.filter(pk=self.project.pk).update(execution_mode='local')
        from devtools import local_box

        self.project.refresh_from_db()
        self.assertEqual(local_box.dial_plane(self.project), 'local')

    def test_the_chat_wire_gets_the_openai_base(self):
        cred = ProjectCredential.objects.get(project=self.project)
        cred.endpoint = {**cred.endpoint, 'compat': {'wire': 'chat-completions'}}
        cred.save()
        self.assertEqual(
            self.runner_creds().json()['endpoint']['base_url'], 'https://gpu.acme.example/v1'
        )

    def test_a_box_runner_gets_the_relay_and_a_job_token_never_the_server(self):
        self.on(base.Workspace.RunsOn.BOX)
        self.running(base.HostWork.Kind.TICKETS)
        body = self.runner_creds().json()
        self.assertNotIn('zz-server-key', str(body))
        self.assertNotIn('gpu.acme.example', str(body))
        self.assertEqual(body['endpoint']['base_url'], base.URLS['endpoint'])
        self.assertTrue(body['endpoint']['token'].startswith('vjt_'))
        self.assertIn('endpoint', JobLlmToken.objects.get().vendors)

    @override_settings(VARIC_BOX_LLM_PROXY=True)
    def test_a_project_whose_ai_is_on_no_server_gets_none(self):
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-cl', name='zz', owner=self.project.owner, worker_model='claude-sonnet-5-5'
        )
        self.project.save(update_fields=['harness'])
        self.assertEqual(self.runner_creds().json()['endpoint'], {})
