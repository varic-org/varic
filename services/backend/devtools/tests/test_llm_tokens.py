"""What a box is handed instead of a model key (R435): a job token and Varic's LLM base URLs.

H6 (`/host/work/{id}/credential/`, the setup agent) and `/runner/credentials/` for a runner
the box supervises both serve a `vjt_…` token scoped to the unit, never the project's key;
`VARIC_BOX_LLM_PROXY=False` is the way back to serving the key. A runner NOT under a box --
the fleet -- is unchanged. The plane decides: a project on the relay with no unit running is
refused, never handed the key.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_tokens
"""

import os
from datetime import timedelta

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from devtools import host_work as hw
from devtools import llm_tokens
from devtools.api.runner_host import NO_BOX_UNIT
from devtools.factories import attach_box, give_anthropic, mkproject
from devtools.models import HostWork, JobLlmToken, RunnerToken, Workspace

URLS = {
    'anthropic': 'https://varic.test/llm/anthropic',
    'openai': 'https://varic.test/llm/openai/v1',
    'google': 'https://varic.test/llm/google/v1beta',
    'endpoint': 'https://varic.test/llm/endpoint',
    'openrouter': 'https://varic.test/llm/openrouter/v1',
}


@override_settings(PUBLIC_APP_URL='https://varic.test')
class TokenServingTestCase(TestCase):
    def setUp(self):
        self.project = mkproject(
            owner=User.objects.create(username='dev'),
            name='acme',
            github_repo='o/acme',
            execution_mode='cloud',
        )
        give_anthropic(self.project, key='sk-ant-real')
        self.host = attach_box(self.project, work_kinds=['setup', 'tickets'])
        Workspace.objects.filter(pk=self.project.workspace_id).update(runs_on=Workspace.RunsOn.BOX)

    def running(self, kind):
        return HostWork.objects.create(
            project=self.project,
            workspace_id=self.project.workspace_id,
            kind=kind,
            state=HostWork.State.RUNNING,
            host=self.host,
            claimed_at=timezone.now(),
            lease_expires_at=timezone.now() + timedelta(minutes=10),
        )

    def h6(self, work):
        return self.client.get(
            f'/api/devtools/host/work/{work.id}/credential/',
            HTTP_AUTHORIZATION=f'Bearer {self.host.bearer}',
        )

    def runner_creds(self):
        token, _ = RunnerToken.objects.get_or_create(project=self.project)
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )


class TestSetupCredential(TokenServingTestCase):
    def test_the_box_gets_a_job_token_and_base_urls_never_the_key(self):
        got = self.h6(self.running(HostWork.Kind.SETUP))
        body = got.json()
        self.assertEqual(got.status_code, 200)
        self.assertNotIn('sk-ant', str(body))
        self.assertEqual(body['anthropic_key'], '')
        self.assertTrue(body['llm_token'].startswith('vjt_'))
        self.assertEqual(body['llm_base_urls'], URLS)

    def test_the_token_is_stored_as_a_hash_scoped_to_the_unit(self):
        work = self.running(HostWork.Kind.SETUP)
        plain = self.h6(work).json()['llm_token']
        row = JobLlmToken.objects.get()
        self.assertNotEqual(row.token_hash, plain)
        self.assertEqual((row.host_work_id, row.project_id), (work.id, self.project.id))
        self.assertEqual(row.vendors, ['anthropic'])
        self.assertEqual(llm_tokens.resolve(plain), row)
        # A job token beside member passes: unchanged kind, no user, keyed by its project.
        self.assertTrue(plain.startswith('vjt_'))
        self.assertEqual((row.kind, row.user_id), ('job', None))
        self.assertEqual(llm_tokens.bucket_key(row), f'p{self.project.id}')

    @override_settings(VARIC_BOX_LLM_PROXY=False)
    def test_the_flag_falls_back_to_serving_the_key(self):
        body = self.h6(self.running(HostWork.Kind.SETUP)).json()
        self.assertEqual(body['anthropic_key'], 'sk-ant-real')
        self.assertEqual(body['llm_token'], '')
        self.assertFalse(JobLlmToken.objects.exists())


class TestRunnerUnderABox(TokenServingTestCase):
    def test_a_runner_the_box_supervises_gets_tokens_and_base_urls(self):
        work = self.running(HostWork.Kind.TICKETS)
        body = self.runner_creds().json()
        self.assertNotIn('sk-ant-real', str(body))
        self.assertTrue(body['anthropic_key'].startswith('vjt_'))
        self.assertEqual(body['provider_keys'], {'anthropic': body['anthropic_key']})
        self.assertEqual(body['llm_base_urls'], URLS)
        self.assertEqual(JobLlmToken.objects.get().host_work_id, work.id)

    def test_a_fleet_runner_is_unchanged(self):
        Workspace.objects.filter(pk=self.project.workspace_id).update(
            runs_on=Workspace.RunsOn.FLEET
        )
        body = self.runner_creds().json()
        self.assertEqual(body['anthropic_key'], 'sk-ant-real')
        self.assertEqual(body['llm_base_urls'], {})

    def test_a_boxed_project_with_no_unit_running_gets_no_model_credentials(self):
        got = self.runner_creds()
        self.assertEqual((got.status_code, got.json()['detail']), (409, NO_BOX_UNIT))
        self.assertNotIn('sk-ant-real', got.content.decode())
        self.assertFalse(JobLlmToken.objects.exists())

    def test_ending_the_unit_revokes_the_runner_token(self):
        work = self.running(HostWork.Kind.TICKETS)
        plain = self.runner_creds().json()['anthropic_key']
        hw.finish(work, state=HostWork.State.DONE, reason='')
        self.assertIsNone(llm_tokens.resolve(plain))

    def test_a_lost_unit_revokes_its_tokens_too(self):
        work = self.running(HostWork.Kind.TICKETS)
        plain = self.runner_creds().json()['anthropic_key']
        HostWork.objects.filter(pk=work.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        hw.reclaim()
        self.assertIsNone(llm_tokens.resolve(plain))
