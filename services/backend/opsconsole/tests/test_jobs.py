"""Job detail, run job history, and log delivery.

Logs are METADATA on the detail endpoint and a stream on their own — a job body
inlined into a list response is how an ops page ends up shipping megabytes. The
404s matter as much as the 200s: a missing job, a missing log and a log_uri
pointing at a file that no longer exists must all be 404, never 500.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.models import DevToolsTicket, Run, RunJob

from ..harness_ops import make_project


class OpsJobDetailTest(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('s', 's@x.com', 'pw', is_staff=True)
        self.client.force_login(self.staff)
        self.owner = User.objects.create_user('o', 'o@x.com', 'pw')
        self.p = make_project(self.owner, name='Gamma')
        self.run = Run.objects.create(owner=self.owner, project=self.p)

    def _ticket(self, tid):
        return DevToolsTicket.objects.create(
            id=tid, agent='a', type='backend', what_to_do='x', owner=self.owner, project=self.p
        )

    def test_job_detail_returns_log_metadata_not_inline_text(self):
        t = self._ticket('NUM-1')  # numeric-ish id but still a string PK
        job = RunJob.objects.create(
            run=self.run, ticket=t, owner=self.owner, project=self.p, log_text='hello log'
        )
        r = self.client.get(f'/ops/jobs/{job.id}')
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertTrue(body['has_log'])
        # The full log is fetched via the stream endpoint, never inlined here.
        self.assertNotIn('log_text', body)

    def test_job_log_stream_falls_back_to_log_text(self):
        t = self._ticket('STREAM-1')
        job = RunJob.objects.create(
            run=self.run, ticket=t, owner=self.owner, project=self.p, log_text='hello stream log'
        )
        r = self.client.get(f'/ops/jobs/{job.id}/log')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'].split(';')[0], 'text/plain')
        body = b''.join(r.streaming_content) if r.streaming else r.content
        self.assertEqual(body, b'hello stream log')

    def test_job_log_404_when_no_log(self):
        t = self._ticket('NOLOG-1')
        job = RunJob.objects.create(
            run=self.run, ticket=t, owner=self.owner, project=self.p
        )  # no log_text, no log_uri
        r = self.client.get(f'/ops/jobs/{job.id}/log')
        self.assertEqual(r.status_code, 404)

    def test_job_detail_404_on_missing(self):
        r = self.client.get('/ops/jobs/99999999')
        self.assertEqual(
            r.status_code, 404, f'missing job must 404, got {r.status_code}: {r.content}'
        )

    def test_run_jobs_lists_jobs(self):
        t = self._ticket('LIST-1')
        RunJob.objects.create(run=self.run, ticket=t, owner=self.owner, project=self.p)
        r = self.client.get(f'/ops/runs/{self.run.id}/jobs')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()), 1)

    def test_non_numeric_ticket_id_serializes(self):
        """DevToolsTicket.id is a CharField (e.g. 'BUG-42'). The ops schemas declare
        ticket_id: int. A non-numeric ticket id must still serialize, not 500."""
        t = self._ticket('BUG-42')
        job = RunJob.objects.create(run=self.run, ticket=t, owner=self.owner, project=self.p)
        r = self.client.get(f'/ops/jobs/{job.id}')
        self.assertEqual(
            r.status_code,
            200,
            f'BUG: non-numeric ticket_id breaks serialization (ticket_id typed as int). '
            f'Got {r.status_code}: {r.content}',
        )
        # And the list endpoint:
        r2 = self.client.get(f'/ops/runs/{self.run.id}/jobs')
        self.assertEqual(
            r2.status_code,
            200,
            f'BUG: non-numeric ticket_id breaks /runs/{{id}}/jobs serialization. '
            f'Got {r2.status_code}: {r2.content}',
        )

    # ── store-backed log streaming ──────────────────────────────────────────────
    def test_job_log_streams_from_store(self):
        import tempfile
        from unittest import mock

        from devtools import logstore

        root = tempfile.mkdtemp(prefix='ops-ls-')
        self.addCleanup(lambda: __import__('shutil').rmtree(root, ignore_errors=True))
        t = self._ticket('STORE-1')
        job = RunJob.objects.create(run=self.run, ticket=t, owner=self.owner, project=self.p)
        with mock.patch.dict('os.environ', {'LOG_STORE_ROOT': root, 'LOG_STORE_BACKEND': 'file'}):
            job.log_uri = logstore.get_log_store().put(job, 'stored body ☃\nline2')
            job.save(update_fields=['log_uri'])
            r = self.client.get(f'/ops/jobs/{job.id}/log')
        self.assertEqual(r.status_code, 200)
        body = b''.join(r.streaming_content) if r.streaming else r.content
        self.assertEqual(body, 'stored body ☃\nline2'.encode())

    def test_job_log_404_when_store_file_missing(self):
        """log_uri points at a file that no longer exists → 404, not 500."""
        t = self._ticket('GONE-1')
        job = RunJob.objects.create(
            run=self.run,
            ticket=t,
            owner=self.owner,
            project=self.p,
            log_uri='file:///tmp/does-not-exist-xyz/job-9.log.gz',
        )
        r = self.client.get(f'/ops/jobs/{job.id}/log')
        self.assertEqual(r.status_code, 404)

    def test_job_log_404_on_missing_job(self):
        r = self.client.get('/ops/jobs/99999999/log')
        self.assertEqual(r.status_code, 404)

    # ── staff-gating for the new endpoints (router auth, but prove it) ──────────
    def test_new_endpoints_reject_non_staff(self):
        t = self._ticket('GATE-1')
        job = RunJob.objects.create(
            run=self.run, ticket=t, owner=self.owner, project=self.p, log_text='x'
        )
        normal = User.objects.create_user('peon', 'p@x.com', 'pw', is_staff=False)
        paths = [f'/ops/jobs/{job.id}', f'/ops/jobs/{job.id}/log']
        # anonymous
        self.client.logout()
        for path in paths:
            r = self.client.get(path)
            self.assertIn(r.status_code, (401, 403), f'{path}: anonymous got {r.status_code}')
        # non-staff
        self.client.force_login(normal)
        for path in paths:
            r = self.client.get(path)
            self.assertIn(
                r.status_code, (401, 403), f'{path}: non-staff got {r.status_code} — LEAK'
            )
