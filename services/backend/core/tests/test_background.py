"""`core.background.submit` on both backends.

    infra/scripts/backend_tests.sh core.tests.test_background

`SimpleTestCase` with the database allowed, not `TestCase`: the threads backend waits for
the caller's commit, and `TestCase`'s wrapping transaction never commits.
"""

import threading
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.db import OperationalError, connection, transaction
from django.test import SimpleTestCase, override_settings, tag

from .. import background
from ..models import BackgroundJob


class Recorder:
    name = 'tests.recorder'

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs, threading.current_thread().name))
        if self.fail:
            raise ValueError('boom')


@override_settings(BACKGROUND_BACKEND='celery')
class CeleryBackend(SimpleTestCase):
    databases = {'default'}

    def test_submit_is_delay_with_the_same_arguments(self):
        task = mock.Mock()
        background.submit(task, 1, 'two', three=3)
        self.assertEqual(task.mock_calls, [mock.call.delay(1, 'two', three=3)])

    def test_submit_inside_a_transaction_enqueues_at_once(self):
        task = mock.Mock()
        with transaction.atomic():
            background.submit(task, 1)
            task.delay.assert_called_once_with(1)


@tag('desktop')
@override_settings(BACKGROUND_BACKEND='threads')
class ThreadsBackend(SimpleTestCase):
    databases = {'default'}

    def tearDown(self):
        background.shutdown(wait=True)
        BackgroundJob.objects.all().delete()

    def test_runs_off_the_calling_thread_with_the_same_arguments(self):
        task = Recorder()
        background.submit(task, 1, two=2)
        background.shutdown(wait=True)
        ((args, kwargs, thread),) = task.calls
        self.assertEqual((args, kwargs), ((1,), {'two': 2}))
        self.assertTrue(thread.startswith('varic-bg'), thread)

    def test_waits_for_the_commit(self):
        task = Recorder()
        with transaction.atomic():
            background.submit(task)
            self.assertTrue(connection.in_atomic_block)
            background.shutdown(wait=True)
            self.assertEqual(task.calls, [])
        background.shutdown(wait=True)
        self.assertEqual(len(task.calls), 1)

    def test_a_rollback_drops_the_task(self):
        task = Recorder()
        with self.assertRaises(RuntimeError), transaction.atomic():
            background.submit(task)
            raise RuntimeError('roll back')
        background.shutdown(wait=True)
        self.assertEqual(task.calls, [])

    def test_a_task_that_raises_is_logged_and_the_pool_survives(self):
        bad, good = Recorder(fail=True), Recorder()
        with self.assertLogs('varic.background', 'ERROR') as logs:
            for _ in range(background.WORKERS + 1):
                background.submit(bad)
            background.shutdown(wait=True)
        self.assertIn('task tests.recorder failed', logs.output[0])
        self.assertIn('ValueError: boom', logs.output[0])
        background.submit(good)
        background.shutdown(wait=True)
        self.assertEqual(len(good.calls), 1)

    def test_a_fast_task_is_quiet_and_a_slow_one_still_warns(self):
        # "done" lines are DEBUG now; a slow task must still reach the default (INFO) view.
        with self.assertNoLogs('varic.background', 'INFO'):
            background._run(Recorder())
        with (
            mock.patch.object(background, 'SLOW_SECONDS', -1),
            self.assertLogs('varic.background', 'WARNING') as logs,
        ):
            background._run(Recorder())
        self.assertIn('task tests.recorder done in', logs.output[0])
        self.assertTrue(logs.output[0].startswith('WARNING:'), logs.output[0])

    def test_a_pool_with_no_readable_backlog_still_runs_the_task(self):
        # The backlog is read from the executor's private attribute, after the task is
        # already submitted. If a Python release renames it, the request must not fail.
        class NoBacklog:
            def __init__(self):
                self.ran = []

            def submit(self, fn, *args, **kwargs):
                self.ran.append(args)

            def shutdown(self, **_kw):
                pass

        pool = NoBacklog()
        task = Recorder()
        with mock.patch.object(background, '_pool', pool):
            background.enqueue(None, task, (1,), {})
        self.assertEqual(pool.ran, [(None, task, (1,), {})])


@tag('desktop')
@override_settings(BACKGROUND_BACKEND='threads')
class Ledger(SimpleTestCase):
    """The `core.BackgroundJob` row behind every task on the threads backend."""

    databases = {'default'}

    def tearDown(self):
        background.shutdown(wait=True)
        BackgroundJob.objects.all().delete()

    def test_a_task_that_returns_leaves_a_done_row_owned_by_this_boot(self):
        background.submit(Recorder(), 1, two=2)
        background.shutdown(wait=True)
        job = BackgroundJob.objects.get()
        self.assertEqual(
            (job.task, job.args, job.kwargs, job.state, job.attempts, job.error),
            ('tests.recorder', [1], {'two': 2}, 'done', 1, ''),
        )
        self.assertEqual(job.boot_id, background.boot_id())
        self.assertIsNotNone(job.started_at)
        self.assertIsNotNone(job.finished_at)

    def test_a_task_that_raises_leaves_a_failed_row_with_the_reason(self):
        with self.assertLogs('varic.background', 'ERROR'):
            background.submit(Recorder(fail=True))
            background.shutdown(wait=True)
        job = BackgroundJob.objects.get()
        self.assertEqual((job.state, job.error), ('failed', 'ValueError: boom'))

    def test_inside_a_transaction_the_row_is_the_callers_own_write(self):
        with transaction.atomic():
            background.submit(Recorder())
            # Visible on the caller's connection before any commit: same transaction.
            self.assertEqual(BackgroundJob.objects.get().state, 'queued')

    def test_a_rollback_takes_the_row_with_it(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            background.submit(Recorder())
            raise RuntimeError('roll back')
        background.shutdown(wait=True)
        self.assertEqual(BackgroundJob.objects.count(), 0)

    def test_outside_a_transaction_the_calling_thread_writes_nothing(self):
        writers = []
        real = background._record

        def record(*args):
            writers.append(threading.current_thread().name)
            return real(*args)

        with mock.patch.object(background, '_record', record):
            background.submit(Recorder())
            background.shutdown(wait=True)
        self.assertEqual(len(writers), 1)
        self.assertTrue(writers[0].startswith('varic-ledger'), writers)
        self.assertEqual(BackgroundJob.objects.get().state, 'done')

    def test_a_row_that_cannot_be_written_does_not_lose_the_task(self):
        task = Recorder()
        with (
            mock.patch.object(background, '_record', side_effect=OperationalError('locked')),
            self.assertLogs('varic.background', 'ERROR') as logs,
        ):
            background.submit(task)
            background.shutdown(wait=True)
        self.assertEqual(len(task.calls), 1)
        self.assertIn('could not be recorded', logs.output[0])

    def test_arguments_that_are_not_json_run_unrecorded(self):
        task = Recorder()
        with self.assertLogs('varic.background', 'WARNING'):
            background.submit(task, object())
            background.shutdown(wait=True)
        self.assertEqual(len(task.calls), 1)
        self.assertEqual(BackgroundJob.objects.count(), 0)

    def test_a_row_that_is_no_longer_queued_is_not_run(self):
        # What keeps a job the boot sweep re-drove from running twice.
        task = Recorder()
        job = BackgroundJob.objects.create(task='tests.recorder', boot_id='x', state='running')
        with self.assertLogs('varic.background', 'WARNING'):
            background.enqueue(job.pk, task, [], {})
            background.shutdown(wait=True)
        self.assertEqual(task.calls, [])

    def test_finished_rows_are_deleted_after_the_retention_and_not_before(self):
        now = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
        old = now - background.RETENTION - timedelta(seconds=1)
        fresh = now - background.RETENTION + timedelta(seconds=1)
        for state, finished in (
            ('done', old),
            ('failed', old),
            ('done', fresh),
            ('queued', None),
            ('running', None),
        ):
            BackgroundJob.objects.create(task='t', boot_id='x', state=state, finished_at=finished)
        self.assertEqual(background.prune(now), 2)
        self.assertEqual(
            sorted(BackgroundJob.objects.values_list('state', flat=True)),
            ['done', 'queued', 'running'],
        )

    def test_hosted_writes_no_row(self):
        with override_settings(BACKGROUND_BACKEND='celery'):
            background.submit(mock.Mock(), 1)
        self.assertEqual(BackgroundJob.objects.count(), 0)


class UnknownBackend(SimpleTestCase):
    @override_settings(BACKGROUND_BACKEND='rq')
    def test_an_unknown_backend_refuses(self):
        with self.assertRaises(ValueError):
            background.submit(mock.Mock())
