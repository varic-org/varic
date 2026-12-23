"""What a box is handed instead of a model key (R435): a job token and Varic's LLM base URLs.

H6 (`/host/work/{id}/credential/`, the setup agent) serves a `vjt_…` token scoped to the
unit, never the project's key; `VARIC_BOX_LLM_PROXY=False` is the way back to serving the key.
The token dies with its unit, finished or lost.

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
from devtools.factories import attach_box, give_anthropic, mkproject
from devtools.models import HostWork, JobLlmToken, Workspace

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
        )
        give_anthropic(self.project, key='sk-ant-real')
        self.host = attach_box(self.project, work_kinds=['setup'])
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
        self.assertTrue(plain.startswith('vjt_'))
        self.assertEqual(llm_tokens.bucket_key(row), f'p{self.project.id}')

    @override_settings(VARIC_BOX_LLM_PROXY=False)
    def test_the_flag_falls_back_to_serving_the_key(self):
        body = self.h6(self.running(HostWork.Kind.SETUP)).json()
        self.assertEqual(body['anthropic_key'], 'sk-ant-real')
        self.assertEqual(body['llm_token'], '')
        self.assertFalse(JobLlmToken.objects.exists())


class TestUnitEnd(TokenServingTestCase):
    def test_ending_the_unit_revokes_its_token(self):
        work = self.running(HostWork.Kind.SETUP)
        plain = self.h6(work).json()['llm_token']
        hw.finish(work, state=HostWork.State.DONE, reason='')
        self.assertIsNone(llm_tokens.resolve(plain))

    def test_a_lost_unit_revokes_its_tokens_too(self):
        work = self.running(HostWork.Kind.SETUP)
        plain = self.h6(work).json()['llm_token']
        HostWork.objects.filter(pk=work.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        hw.reclaim()
        self.assertIsNone(llm_tokens.resolve(plain))
