import json as _json

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import (
    DevToolsTicket,
    Run,
    RunJob,
    RunnerToken,
)


class RunErrorFieldsTest(TestCase):
    """Honest workflow status: complete_job persists error_kind/error_message on the
    RunJob and denormalizes the first failed job's error onto the Run."""

    def setUp(self):
        self.user = User.objects.create_user('err_user', 'err@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token

    def _claim(self, tid):
        # Creates a ticket then claims it via the runner API; returns (job_id, run_id).
        DevToolsTicket.objects.create(
            id=tid,
            agent='a',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
        )
        resp = self.client.get(
            '/api/devtools/runner/next-job-v2/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        return data['job_ids'][0], data['run_id']

    def _complete(self, job_id, payload):
        resp = self.client.post(
            f'/api/devtools/runner/jobs/{job_id}/complete/',
            data=_json.dumps(payload),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_failed_job_persists_error_fields(self):
        job_id, run_id = self._claim('ERR-1')
        self._complete(
            job_id,
            {
                'status': 'failed',
                'error_kind': 'infra',
                'error_message': 'Anthropic rejected the API key (401) — '
                'fix the key in project settings.',
            },
        )
        job = RunJob.objects.get(id=job_id)
        self.assertEqual(job.error_kind, 'infra')
        self.assertIn('rejected the API key', job.error_message)
        run = Run.objects.get(id=run_id)
        self.assertEqual(run.status, Run.Status.FAILED)
        self.assertEqual(run.error_kind, 'infra')
        self.assertIn('rejected the API key', run.error_message)

    def test_done_job_leaves_error_fields_blank(self):
        job_id, run_id = self._claim('ERR-2')
        self._complete(job_id, {'status': 'done'})
        job = RunJob.objects.get(id=job_id)
        self.assertEqual(job.error_kind, '')
        self.assertEqual(job.error_message, '')
        run = Run.objects.get(id=run_id)
        self.assertEqual(run.status, Run.Status.DONE)
        self.assertEqual(run.error_kind, '')
        self.assertEqual(run.error_message, '')

    def test_failed_job_without_error_fields_back_compat(self):
        # Old runners send only {'status': 'failed'} — fields stay blank, nothing breaks.
        job_id, run_id = self._claim('ERR-3')
        self._complete(job_id, {'status': 'failed'})
        job = RunJob.objects.get(id=job_id)
        self.assertEqual(job.error_kind, '')
        run = Run.objects.get(id=run_id)
        self.assertEqual(run.status, Run.Status.FAILED)
        self.assertEqual(run.error_kind, '')
        self.assertEqual(run.error_message, '')

    def test_delivery_error_kind_persists(self):
        job_id, run_id = self._claim('ERR-4')
        self._complete(
            job_id,
            {
                'status': 'failed',
                'error_kind': 'delivery',
                'error_message': 'git push of runner/job-1 failed: denied',
            },
        )
        job = RunJob.objects.get(id=job_id)
        self.assertEqual(job.error_kind, 'delivery')
        run = Run.objects.get(id=run_id)
        self.assertEqual(run.error_kind, 'delivery')

    def test_error_message_secrets_are_scrubbed(self):
        # Defense in depth: error_message renders verbatim in the UI — URL userinfo
        # and token-shaped strings from git/gh stderr must never be persisted.
        job_id, run_id = self._claim('ERR-5')
        leak = (
            'git push of runner/job-9 failed: fatal: unable to access '
            "'https://x-access-token:ghp_%s@github.com/o/r.git/'" % ('a' * 36)
        )
        self._complete(
            job_id, {'status': 'failed', 'error_kind': 'delivery', 'error_message': leak}
        )
        job = RunJob.objects.get(id=job_id)
        self.assertNotIn('ghp_' + 'a' * 36, job.error_message)
        self.assertIn('https://***@github.com/o/r.git', job.error_message)
        run = Run.objects.get(id=run_id)
        self.assertNotIn('ghp_' + 'a' * 36, run.error_message)

    def test_model_credentials_are_scrubbed_by_shape_and_by_value(self):
        from ..models import ProjectCredential

        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.endpoint = {'base_url': 'https://gpu.acme.example', 'auth_token': 'zz-my-server-key'}
        cred.save()
        leaked = [
            'zz-my-server-key',
            'vjt_' + 'j' * 40,
            'AIza' + 'g' * 35,
            'sk-proj-' + 'o' * 40,
            'eyJhbGciOiJIUzI1NiJ9.eyJleHAiOjE3MDB9.c2lnbmF0dXJl',
        ]
        job_id, _ = self._claim('ERR-6')
        self._complete(job_id, {'status': 'failed', 'error_kind': 'infra',
                                'error_message': 'pi said: ' + ' '.join(leaked)})  # fmt: skip
        job = RunJob.objects.get(id=job_id)
        for secret in leaked:
            self.assertNotIn(secret, job.error_message)
            self.assertNotIn(secret, job.ticket.last_run_note)
