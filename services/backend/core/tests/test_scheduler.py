"""`core.scheduler`: what is due, what is skipped, what is reported, and one pass end to end.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_scheduler

No test sleeps: `plan` and `tick` take the time as an argument. The pass tests are
`SimpleTestCase` with the database allowed, like `test_background`: a fired task runs through
`background._run`, which refuses to start inside `TestCase`'s wrapping transaction.
"""

from datetime import UTC, datetime, timedelta
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings, tag
from django_celery_beat.models import CrontabSchedule, IntervalSchedule, PeriodicTask

from .. import scheduler

NOW = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
FIVE_MINUTES = timedelta(minutes=5)


def row(pk, task, every=5, period='minutes', last=None):
    interval = IntervalSchedule(every=every, period=period) if every else None
    return PeriodicTask(id=pk, name=f'row {pk}', task=task, interval=interval, last_run_at=last)


@tag('desktop')
class Due(SimpleTestCase):
    def test_a_row_that_never_ran_is_due(self):
        self.assertTrue(scheduler.is_due(None, FIVE_MINUTES, NOW))

    def test_due_exactly_when_the_interval_has_passed(self):
        self.assertFalse(scheduler.is_due(NOW - timedelta(seconds=299), FIVE_MINUTES, NOW))
        self.assertTrue(scheduler.is_due(NOW - timedelta(seconds=300), FIVE_MINUTES, NOW))

    def test_a_last_run_in_the_future_is_due(self):
        self.assertTrue(scheduler.is_due(NOW + timedelta(hours=3), FIVE_MINUTES, NOW))


@tag('desktop')
class Plan(SimpleTestCase):
    def test_due_rows_come_back_with_their_task_in_row_order(self):
        rows = [row(1, 'a'), row(2, 'b', last=NOW - timedelta(minutes=1)), row(3, 'c')]
        due, problems = scheduler.plan(rows, {'a': 'A', 'b': 'B', 'c': 'C'}, NOW, {})
        self.assertEqual([(r.id, t) for r, t in due], [(1, 'A'), (3, 'C')])
        self.assertEqual(problems, [])

    def test_the_interval_is_the_rows_own_period(self):
        rows = [row(1, 'a', every=90, period='seconds', last=NOW - timedelta(seconds=89))]
        self.assertEqual(scheduler.plan(rows, {'a': 'A'}, NOW, {})[0], [])
        rows[0].last_run_at = NOW - timedelta(seconds=90)
        self.assertEqual(len(scheduler.plan(rows, {'a': 'A'}, NOW, {})[0]), 1)

    def test_what_this_process_fired_wins_over_the_row(self):
        rows = [row(1, 'a')]  # read before our own write landed: last_run_at still empty
        self.assertEqual(scheduler.plan(rows, {'a': 'A'}, NOW, {1: NOW})[0], [])

    def test_the_box_work_reclaim_and_the_scan_reclaim_both_run(self):
        # The box agent on this computer holds setup units on a lease, like any box.
        self.assertEqual(scheduler.DESKTOP_PERIODIC_SKIP, frozenset())
        names = ['devtools.tasks.reclaim_stale_work', 'devtools.tasks.reclaim_stale_scans']
        rows = [row(i, name) for i, name in enumerate(names)]
        due, problems = scheduler.plan(rows, dict.fromkeys(names, 'task'), NOW, {})
        self.assertEqual([r.task for r, _ in due], names)
        self.assertEqual(problems, [])

    def test_an_unknown_task_name_is_a_problem_not_a_run(self):
        due, problems = scheduler.plan([row(7, 'no.such.task')], {}, NOW, {})
        self.assertEqual(due, [])
        ((key, message),) = problems
        self.assertEqual(key, (7, 'unknown'))
        self.assertIn('no.such.task', message)

    def test_a_row_with_no_schedule_is_a_problem_not_a_run(self):
        due, problems = scheduler.plan([row(8, 'a', every=None)], {'a': 'A'}, NOW, {})
        self.assertEqual(due, [])
        self.assertEqual([key for key, _ in problems], [(8, 'schedule')])

    def test_an_every_minute_crontab_is_due_on_the_minute_not_a_minute_after_the_last_run(self):
        cron = row(9, 'a', every=None, last=NOW - timedelta(seconds=5))  # ran at 11:59:55
        cron.crontab = CrontabSchedule(minute='*', hour='*')
        self.assertEqual(len(scheduler.plan([cron], {'a': 'A'}, NOW, {})[0]), 1)  # 12:00:00
        cron.last_run_at = NOW
        later = NOW + timedelta(seconds=59)
        self.assertEqual(scheduler.plan([cron], {'a': 'A'}, later, {}), ([], []))


class Recorder:
    def __init__(self, name, fail=False):
        self.name, self.fail, self.calls = name, fail, []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.fail:
            raise ValueError('boom')


@tag('desktop')
class Pass(SimpleTestCase):
    databases = {'default'}

    def setUp(self):
        # Rows the migrations created stay out of the way: only these four are enabled.
        others = list(PeriodicTask.objects.filter(enabled=True).values_list('id', flat=True))
        PeriodicTask.objects.filter(id__in=others).update(enabled=False)
        self.addCleanup(lambda: PeriodicTask.objects.filter(id__in=others).update(enabled=True))
        every, _ = IntervalSchedule.objects.get_or_create(every=5, period='minutes')
        cron = CrontabSchedule.objects.create(minute='0', hour='4')
        self.addCleanup(cron.delete)
        make = PeriodicTask.objects.create
        self.rows = [
            make(name='t-fails', task='t.fails', interval=every),
            make(name='t-ok', task='t.ok', interval=every, args='[1]', kwargs='{"two": 2}'),
            make(name='t-unknown', task='t.unknown', interval=every),
            make(name='t-cron', task='t.cron', crontab=cron),
        ]
        self.addCleanup(lambda: PeriodicTask.objects.filter(name__startswith='t-').delete())
        self.fails, self.ok = Recorder('t.fails', fail=True), Recorder('t.ok')
        self.cron = Recorder('t.cron')
        self.registry = {'t.fails': self.fails, 't.ok': self.ok, 't.cron': self.cron}
        for name in ('_fired', '_reported'):
            patcher = mock.patch.object(scheduler, name, type(getattr(scheduler, name))())
            patcher.start()
            self.addCleanup(patcher.stop)

    def tick(self, now):
        with self.assertLogs('varic', level='INFO') as logs:
            scheduler.tick(now, self.registry)
        return [r.getMessage() for r in logs.records if r.levelname == 'ERROR']

    def test_a_pass_fires_what_is_due_and_a_failing_task_does_not_stop_the_next(self):
        errors = self.tick(NOW)
        self.assertEqual(self.fails.calls, [((), {})])
        self.assertEqual(self.ok.calls, [((1,), {'two': 2})])
        self.assertEqual(self.cron.calls, [((), {})])
        # the failing task's traceback, the unknown name: one each
        self.assertEqual(len(errors), 2, errors)
        ok = PeriodicTask.objects.get(name='t-ok')
        self.assertEqual((ok.last_run_at, ok.total_run_count), (NOW, 1))

    def test_nothing_fires_again_until_the_interval_passes_and_bad_rows_are_reported_once(self):
        self.tick(NOW)
        with self.assertNoLogs('varic', level='INFO'):
            scheduler.tick(NOW + timedelta(seconds=299), self.registry)
        self.assertEqual(len(self.ok.calls), 1)
        errors = self.tick(NOW + FIVE_MINUTES)
        self.assertEqual(len(self.ok.calls), 2)
        self.assertEqual(len(errors), 1, errors)  # only the failing task; bad rows already said

    def test_a_routine_pass_that_fires_clean_tasks_is_quiet_at_info(self):
        # Every minute's 'firing x' / 'task x done' at INFO buried the developer log.
        PeriodicTask.objects.filter(name__in=['t-fails', 't-unknown']).delete()
        with self.assertNoLogs('varic', level='INFO'):
            scheduler.tick(NOW, self.registry)
        self.assertEqual(len(self.ok.calls), 1)

    def test_last_run_at_from_an_earlier_process_is_honoured(self):
        PeriodicTask.objects.filter(name__startswith='t-').update(last_run_at=NOW)
        self.registry['t.unknown'] = self.ok
        with self.assertNoLogs('varic', level='INFO'):
            scheduler.tick(NOW + timedelta(minutes=4), self.registry)
        self.assertEqual((self.ok.calls, self.fails.calls, self.cron.calls), ([], [], []))
        self.tick(datetime(2026, 10, 6, 4, 0, 3, tzinfo=UTC))  # the crontab's 04:00 slot
        self.assertEqual(len(self.cron.calls), 1)


@tag('desktop')
class Start(SimpleTestCase):
    @override_settings(BACKGROUND_BACKEND='celery')
    def test_start_refuses_any_backend_but_threads(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'desktop profile only'):
            scheduler.start()
        self.assertIsNone(scheduler._thread)
