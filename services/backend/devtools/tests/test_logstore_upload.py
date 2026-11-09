"""The decoupled log upload endpoint — POST /runner/jobs/{id}/log/.

The log ships separately from completion: this sets the pointers and never touches job
status, overwrites idempotently, survives a store failure by falling back to log_text, and
404s for a missing job or a cross-project token without writing anything.

DB-GATED: needs the Postgres test DB (see how test_claim_gate.py is run).
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from devtools import logstore
from devtools.models import (
    DevToolsTicket,
    Run,
    RunJob,
    RunnerToken,
)

from ..factories import mkproject


class UploadJobLogTest(TestCase):
    LOG = '/api/devtools/runner/jobs/{}/log/'

    def setUp(self):
        self.owner = User.objects.create(username='owner')
        self.project = mkproject(harness=None, owner=self.owner, name='p', github_repo='octo/hello')
        self.token = RunnerToken.objects.create(project=self.project)
        self.run = Run.objects.create(owner=self.owner, project=self.project)
        import tempfile

        self.root = tempfile.mkdtemp(prefix='ls-log-')
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))

    def _job(self, tid='T-1', status='done'):
        ticket = DevToolsTicket.objects.create(
            id=tid,
            project=self.project,
            owner=self.owner,
            status='done',
            what_to_do='do',
            acceptance_criteria='ac',
        )
        return RunJob.objects.create(
            run=self.run, ticket=ticket, owner=self.owner, project=self.project, status=status
        )

    def _post(self, job_id, log_text='LOG', token=None):
        return self.client.post(
            self.LOG.format(job_id),
            data={'log_text': log_text},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {(token or self.token).token}',
        )

    def test_stores_log_and_sets_pointers(self):
        job = self._job()
        with mock.patch.dict(
            os.environ, {'LOG_STORE_ROOT': self.root, 'LOG_STORE_BACKEND': 'file'}
        ):
            r = self._post(job.id, log_text='decoupled log body')
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertTrue(job.log_uri.startswith('file://'), job.log_uri)
        self.assertEqual(job.log_size_bytes, len(b'decoupled log body'))
        self.assertIsNotNone(job.log_stored_at)
        self.assertEqual(job.log_text, '')
        self.assertEqual(job.status, 'done')  # never touched by log upload
        with mock.patch.dict(os.environ, {'LOG_STORE_ROOT': self.root}):
            self.assertEqual(logstore.read(job.log_uri), b'decoupled log body')

    def test_overwrite_is_idempotent(self):
        job = self._job()
        with mock.patch.dict(
            os.environ, {'LOG_STORE_ROOT': self.root, 'LOG_STORE_BACKEND': 'file'}
        ):
            self._post(job.id, log_text='first')
            r = self._post(job.id, log_text='second')
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.log_size_bytes, len(b'second'))
        with mock.patch.dict(os.environ, {'LOG_STORE_ROOT': self.root}):
            self.assertEqual(logstore.read(job.log_uri), b'second')

    def test_store_failure_is_non_fatal(self):
        job = self._job()
        boom = mock.Mock()
        boom.put.side_effect = OSError('disk on fire')
        with mock.patch('devtools.api.get_log_store', return_value=boom):
            r = self._post(job.id, log_text='body')
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.log_text, 'body')  # fell back
        self.assertEqual(job.log_uri, '')

    def test_missing_job_404(self):
        r = self._post(999999, log_text='x')
        self.assertEqual(r.status_code, 404)

    def test_cross_project_token_404(self):
        other_owner = User.objects.create(username='other')
        other_project = mkproject(harness=None, owner=other_owner, name='q')
        other_token = RunnerToken.objects.create(project=other_project)
        job = self._job()
        r = self._post(job.id, log_text='x', token=other_token)
        self.assertEqual(r.status_code, 404)
        job.refresh_from_db()
        self.assertEqual(job.log_uri, '')  # untouched
