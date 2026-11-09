"""Setup on the user's own server (R?): it runs on the writer the harness names there, once
that model passed Test server; this computer is handed the server itself, and a box only
what the connect found -- it dials Varic's relay on a job token, never the server's key.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_own_server
"""

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from .. import (  # noqa: F401 -- `api` first: the family head
    api,
    host_work,
    host_work_gate,
    setup_models,
)
from ..models import DevToolsHarness, Project, ProjectCredential

SERVER = 'https://gpu-01.acme.example'
OWN = 'endpoint/qwen3:8b'


class SetupOnOwnServerTest(TestCase):
    def setUp(self):
        user = User.objects.create(username='zz-own-setup')
        self.project = Project.objects.create(owner=user, name='zz', github_repo='zz/zz')
        self.project.harness = DevToolsHarness.objects.create(
            id='zz-own', name='zz', owner=user, worker_model=OWN, review_model=OWN
        )
        self.project.save(update_fields=['harness'])

    def serve(self, verdict='ready'):
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.endpoint = {
            'base_url': SERVER,
            'auth_token': 'zz-server-key',
            'models': ['qwen3:8b'],
            'compat': {'wire': 'chat-completions', 'models': {'qwen3:8b': {'window': 16384}}},
            'checks': {'v': 2, 'models': {'qwen3:8b': {'verdict': verdict}}},
        }
        cred.save()

    def missing(self):
        work = SimpleNamespace(project=Project.objects.get(pk=self.project.pk), kind='setup')
        with mock.patch('devtools.local_box.runs_here', return_value=True):
            return host_work_gate.credential_missing(work)

    def test_it_waits_for_a_server_then_for_test_server_then_runs(self):
        self.assertEqual(setup_models.refusal(self.project), '')
        self.assertIn('no server connected', self.missing())
        self.serve(verdict='not_ready')
        self.assertIn("hasn't passed Test server", self.missing())
        self.serve()
        self.assertEqual(self.missing(), '')

    def test_this_computer_is_handed_the_server_and_what_the_connect_found(self):
        self.serve()
        conn = setup_models.endpoint_for(self.project, with_address=True)
        self.assertEqual(setup_models.models_for(self.project)['model'], OWN)
        self.assertEqual((conn['base_url'], conn['token']), (SERVER, 'zz-server-key'))
        self.assertEqual((conn['wire'], conn['window']), ('chat-completions', 16384))

    def test_a_box_gets_a_job_token_and_the_relay_never_the_address_or_key(self):
        self.serve()
        with (
            self.settings(VARIC_BOX_LLM_PROXY=True, PUBLIC_APP_URL='https://varic.test'),
            mock.patch('devtools.llm_tokens.mint', return_value='vjt_zz') as mint,
        ):
            out = setup_models.for_a_box(object(), self.project)
        self.assertEqual(mint.call_args.args[1], ['endpoint'])
        self.assertEqual(out['llm_base_urls']['endpoint'], 'https://varic.test/llm/endpoint')
        self.assertEqual(out['endpoint']['wire'], 'chat-completions')
        self.assertNotIn('base_url', out['endpoint'])
        self.assertNotIn('zz-server-key', str(out))
