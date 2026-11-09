"""The backfill_job_logs management command.

Externalizes only rows that have log_text and no log_uri, never clobbers a row that already
has a uri, writes nothing under --dry-run, blanks the text only AFTER the store write under
--clear-text, and leaves the text intact when the store throws.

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
    Project,
    Run,
    RunJob,
)


class BackfillCommandTest(TestCase):
    def setUp(self):
        self.owner = User.objects.create(username='owner')
        self.project = Project.objects.create(owner=self.owner, name='p')
        self.run = Run.objects.create(owner=self.owner, project=self.project)
        import tempfile

        self.root = tempfile.mkdtemp(prefix='ls-bf-')
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))
        self._n = 0

    def _job(self, log_text='', log_uri=''):
        self._n += 1
        t = DevToolsTicket.objects.create(
            id=f'BF-{self._n}',
            project=self.project,
            owner=self.owner,
            what_to_do='do',
            acceptance_criteria='ac',
        )
        return RunJob.objects.create(
            run=self.run,
            ticket=t,
            owner=self.owner,
            project=self.project,
            log_text=log_text,
            log_uri=log_uri,
        )

    def _run(self, **opts):
        from django.core.management import call_command

        with mock.patch.dict(
            os.environ, {'LOG_STORE_ROOT': self.root, 'LOG_STORE_BACKEND': 'file'}
        ):
            call_command('backfill_job_logs', **opts)

    def test_externalizes_only_rows_with_text_and_empty_uri(self):
        with_text = self._job(log_text='needs backfill')
        already = self._job(log_text='nope', log_uri='file:///x/y.gz')
        empty = self._job(log_text='')
        self._run()
        with_text.refresh_from_db()
        already.refresh_from_db()
        empty.refresh_from_db()
        # Backfilled row got a uri + size, text retained (no --clear-text).
        self.assertTrue(with_text.log_uri.startswith('file://'))
        self.assertEqual(with_text.log_size_bytes, len(b'needs backfill'))
        self.assertEqual(with_text.log_text, 'needs backfill')
        with mock.patch.dict(os.environ, {'LOG_STORE_ROOT': self.root}):
            self.assertEqual(logstore.read(with_text.log_uri), b'needs backfill')
        # A row that already had a uri is untouched.
        self.assertEqual(already.log_uri, 'file:///x/y.gz')
        # Empty-text row is skipped entirely.
        self.assertEqual(empty.log_uri, '')

    def test_idempotent_rerun_does_not_clobber(self):
        job = self._job(log_text='once')
        self._run()
        job.refresh_from_db()
        first_uri = job.log_uri
        self._run()  # second pass
        job.refresh_from_db()
        self.assertEqual(job.log_uri, first_uri)  # unchanged, not re-written

    def test_dry_run_writes_nothing(self):
        job = self._job(log_text='dry')
        self._run(dry_run=True)
        job.refresh_from_db()
        self.assertEqual(job.log_uri, '')
        self.assertIsNone(job.log_size_bytes)
        # No file written to the store root.
        found = []
        for _root, _dirs, files in os.walk(self.root):
            found.extend(files)
        self.assertEqual(found, [])

    def test_clear_text_blanks_text_only_after_store_write(self):
        job = self._job(log_text='clear me')
        self._run(clear_text=True)
        job.refresh_from_db()
        self.assertTrue(job.log_uri.startswith('file://'))
        self.assertEqual(job.log_text, '')  # text blanked
        with mock.patch.dict(os.environ, {'LOG_STORE_ROOT': self.root}):
            self.assertEqual(logstore.read(job.log_uri), b'clear me')

    def test_store_failure_leaves_text_intact(self):
        job = self._job(log_text='keep me')
        boom = mock.Mock()
        boom.put.side_effect = OSError('store down')
        with mock.patch(
            'devtools.management.commands.backfill_job_logs.get_log_store', return_value=boom
        ):
            from django.core.management import call_command

            call_command('backfill_job_logs', clear_text=True)
        job.refresh_from_db()
        self.assertEqual(job.log_uri, '')  # not set
        self.assertEqual(job.log_text, 'keep me')  # NOT cleared on failure
