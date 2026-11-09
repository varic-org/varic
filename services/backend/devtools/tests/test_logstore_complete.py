"""complete_job's log write path — the prod-critical one.

status/completed_at MUST be saved even when put() throws (the log falls back to log_text
and the ticket still transitions); the happy path externalizes and empties log_text; a
status-only or empty-log_text completion stores nothing; a terminal job is idempotent; a
cross-project token cannot complete. The store under test is test_logstore_store.py.

DB-GATED: needs the Postgres test DB (see how test_claim_gate.py is run).
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from devtools import logstore
from devtools.models import (
    DevToolsTicket,
    Run,
    RunJob,
    RunnerToken,
)

from ..factories import mkproject


class CompleteJobLogStoreTest(TestCase):
    COMPLETE = '/api/devtools/runner/jobs/{}/complete/'

    def setUp(self):
        self.owner = User.objects.create(username='owner')
        self.project = mkproject(harness=None, owner=self.owner, name='p', github_repo='octo/hello')
        self.token = RunnerToken.objects.create(project=self.project)
        self.run = Run.objects.create(owner=self.owner, project=self.project)
        import tempfile

        self.root = tempfile.mkdtemp(prefix='ls-cj-')
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))

    def _ticket(self, tid='T-1', status='in_progress'):
        return DevToolsTicket.objects.create(
            id=tid,
            project=self.project,
            owner=self.owner,
            status=status,
            what_to_do='do',
            acceptance_criteria='ac',
        )

    def _job(self, ticket, status='running'):
        return RunJob.objects.create(
            run=self.run, ticket=ticket, owner=self.owner, project=self.project, status=status
        )

    def _post(self, job, status='done', log_text='LOG'):
        return self.client.post(
            self.COMPLETE.format(job.id),
            data={'status': status, 'log_text': log_text},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )

    @override_settings()
    def test_happy_path_externalizes_log(self):
        job = self._job(self._ticket())
        with mock.patch.dict(
            os.environ, {'LOG_STORE_ROOT': self.root, 'LOG_STORE_BACKEND': 'file'}
        ):
            r = self._post(job, status='done', log_text='hello world log')
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
        self.assertIsNotNone(job.completed_at)
        self.assertTrue(job.log_uri.startswith('file://'), job.log_uri)
        self.assertEqual(job.log_size_bytes, len(b'hello world log'))
        self.assertIsNotNone(job.log_stored_at)
        self.assertEqual(job.log_text, '')  # text emptied once externalized
        # Retrievable + byte-equal.
        with mock.patch.dict(os.environ, {'LOG_STORE_ROOT': self.root}):
            self.assertEqual(logstore.read(job.log_uri), b'hello world log')

    def test_store_failure_does_not_500_and_keeps_status(self):
        """If put() throws, completion still succeeds: status/completed_at saved,
        log falls back to log_text, log_uri stays empty."""
        job = self._job(self._ticket())
        boom = mock.Mock()
        boom.put.side_effect = OSError('disk on fire')
        with mock.patch('devtools.api.get_log_store', return_value=boom):
            r = self._post(job, status='failed', log_text='fallback log body')
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')  # status saved
        self.assertIsNotNone(job.completed_at)  # completed_at saved
        self.assertEqual(job.log_text, 'fallback log body')  # fell back
        self.assertEqual(job.log_uri, '')
        self.assertIsNone(job.log_size_bytes)
        self.assertIsNone(job.log_stored_at)

    def test_store_failure_ticket_still_transitions(self):
        ticket = self._ticket(status='in_progress')
        job = self._job(ticket)
        boom = mock.Mock()
        boom.put.side_effect = RuntimeError('store down')
        with mock.patch('devtools.api.get_log_store', return_value=boom):
            r = self._post(job, status='done', log_text='x')
        self.assertEqual(r.status_code, 200, r.content)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'done')

    def test_status_only_completes_without_storing_log(self):
        """New contract: completion carries no log_text. The job is marked done
        and NO log is stored — the log ships separately via /jobs/{id}/log/."""
        job = self._job(self._ticket())
        boom = mock.Mock()
        boom.put.side_effect = AssertionError('put must not run on status-only complete')
        with mock.patch('devtools.api.get_log_store', return_value=boom):
            r = self.client.post(
                self.COMPLETE.format(job.id),
                data={'status': 'done'},  # no log_text at all
                content_type='application/json',
                HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
            )
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
        self.assertIsNotNone(job.completed_at)
        self.assertEqual(job.log_uri, '')
        self.assertIsNone(job.log_size_bytes)
        self.assertIsNone(job.log_stored_at)

    def test_empty_log_text_completes_without_storing_log(self):
        """An explicit empty log_text is treated the same as absent: complete,
        don't store."""
        job = self._job(self._ticket())
        boom = mock.Mock()
        boom.put.side_effect = AssertionError('put must not run for empty log_text')
        with mock.patch('devtools.api.get_log_store', return_value=boom):
            r = self._post(job, status='done', log_text='')
        self.assertEqual(r.status_code, 200, r.content)
        job.refresh_from_db()
        self.assertEqual(job.status, 'done')
        self.assertEqual(job.log_uri, '')
        self.assertIsNone(job.log_size_bytes)

    def test_idempotent_terminal_job_ignored(self):
        """A second complete on an already-terminal job is a no-op 200 — it must
        not re-write the log or clobber the prior store result."""
        job = self._job(self._ticket(), status='done')
        job.log_uri = 'file:///already/there.log.gz'
        job.save(update_fields=['log_uri'])
        boom = mock.Mock()
        boom.put.side_effect = AssertionError('put must not be called again')
        with mock.patch('devtools.api.get_log_store', return_value=boom):
            r = self._post(job, status='failed', log_text='new')
        self.assertEqual(r.status_code, 200)
        job.refresh_from_db()
        self.assertEqual(job.log_uri, 'file:///already/there.log.gz')
        self.assertEqual(job.status, 'done')  # unchanged

    def test_cross_project_token_cannot_complete(self):
        other_owner = User.objects.create(username='other')
        other_project = mkproject(harness=None, owner=other_owner, name='q')
        other_token = RunnerToken.objects.create(project=other_project)
        job = self._job(self._ticket())
        r = self.client.post(
            self.COMPLETE.format(job.id),
            data={'status': 'done', 'log_text': 'x'},
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {other_token.token}',
        )
        self.assertEqual(r.status_code, 404)
        job.refresh_from_db()
        self.assertEqual(job.status, 'running')  # untouched
