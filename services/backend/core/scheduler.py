"""The desktop profile's stand-in for celery beat: one daemon thread in the gunicorn worker.

Hosted runs `celery beat` with the database scheduler. The desktop profile has no broker and
no beat, so this thread reads the SAME `django_celery_beat.PeriodicTask` interval rows the
migrations create — an interval cannot drift between the two profiles — and calls each due
task on its own thread through `background._run`.

STARTED IN EXACTLY ONE PLACE: `config/gunicorn_desktop.py`'s `post_worker_init`. Not from
`AppConfig.ready()`, so `manage.py migrate`, `manage.py test` and a shell never tick.
`start()` raises under any backend but `threads` (hosted has beat; two schedulers would fire
every task twice), and raises on a second call in the same process.

WHEN A TASK IS DUE. `last_run_at` is honoured and written, as beat does: a row is due when it
has never run, or its interval has passed since `last_run_at`. So the first pass after a
first boot runs everything once, and a laptop that is opened for two minutes at a time still
reaps — the interval is measured across restarts, not from each boot. A crontab row is due once
one of its slots has passed since `last_run_at` (`cron_due`). The write is one
`UPDATE` per fired task, made BEFORE the task and outside any transaction; the scheduler
never holds the write lock while a task runs. If the clock went backwards past `last_run_at`
the row is due, rather than silent until the old time comes round again.

WHAT IS NOT HONOURED: `one_off`, `start_time`, `expires`, queues and routing. No row uses
them. A solar or clocked row is reported as an ERROR once per process and skipped,
as is a row naming a task that is not registered.

`DESKTOP_PERIODIC_SKIP` is empty. `reclaim_stale_work` runs: the box agent on this
computer holds setup units on a lease like any box (`devtools/local_box.py`), and one it
stops extending must be ended by name. `reclaim_stale_scans` reclaims `ProjectRulebook`
scan leases, which a local project's runner takes too.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_scheduler
"""

import json
import logging
import os
import threading
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connections
from django.db.models import F
from django.utils import timezone

from . import background

log = logging.getLogger('varic.scheduler')

TICK_SECONDS = 5
FIRST_PASS_SECONDS = 10
DESKTOP_PERIODIC_SKIP = frozenset()

_lock = threading.Lock()
_thread = None
_stop = threading.Event()
_fired = {}  # PeriodicTask.id -> when this process last fired it
_reported = set()  # problems already logged, so a bad row is one ERROR and not one per pass


def is_due(last, every, now) -> bool:
    return last is None or now < last or now - last >= every


def cron_due(crontab, last, now) -> bool:
    """A crontab row is due once a slot of its five fields has passed since `last`: on the
    clock, as beat runs it, not one interval after the process happened to start."""
    from agents_core.triggers import next_fire

    expr = ' '.join((crontab.minute, crontab.hour, crontab.day_of_month, crontab.month_of_year,
                     crontab.day_of_week))  # fmt: skip
    return (
        last is None
        or now < last
        or next_fire({'cron': expr, 'tz': str(crontab.timezone)}, last) <= now
    )


def plan(rows, registry, now, fired):
    """Split enabled `PeriodicTask` rows into `(due, problems)`. Pure: no query, no clock.

    `due` is `[(row, task)]` in row order; `problems` is `[(key, message)]` for rows that can
    never run here. `fired` (row id -> datetime) wins over the row's `last_run_at`, so a row
    read before this process's own write landed is not fired twice."""
    due, problems = [], []
    for row in rows:
        if row.task in DESKTOP_PERIODIC_SKIP:
            continue
        if row.interval is None and row.crontab is None:
            problems.append(
                (
                    (row.id, 'schedule'),
                    f'periodic task {row.name!r} ({row.task}) has no interval or crontab schedule; '
                    'the desktop scheduler runs those only',
                )
            )
            continue
        task = registry.get(row.task)
        if task is None:
            problems.append(
                (
                    (row.id, 'unknown'),
                    f'periodic task {row.name!r} names {row.task!r}, which is not a registered task',
                )
            )
            continue
        last = fired.get(row.id, row.last_run_at)
        if row.crontab is not None:
            if cron_due(row.crontab, last, now):
                due.append((row, task))
        elif is_due(last, timedelta(**{row.interval.period: row.interval.every}), now):
            due.append((row, task))
    return due, problems


def registry():
    """The celery app's task registry, with every app's `tasks` module imported. A worker or
    beat does that import at boot; a gunicorn worker imports a task module only when a
    request happens to reach a view that needs it."""
    from celery import current_app

    current_app.loader.import_default_modules()
    return current_app.tasks


def tick(now, tasks):
    """One pass: fire what is due, one after another, on the calling thread."""
    from django_celery_beat.models import PeriodicTask

    rows = list(
        PeriodicTask.objects.filter(enabled=True)
        .select_related('interval', 'crontab')
        .order_by('id')
    )
    due, problems = plan(rows, tasks, now, _fired)
    for key, message in problems:
        if key not in _reported:
            _reported.add(key)
            log.error(message)
    for row, task in due:
        if _stop.is_set():
            return
        # `.update()`, not `.save()`: one statement, and none of django_celery_beat's
        # save signals, which write a second table on every save.
        PeriodicTask.objects.filter(pk=row.pk).update(
            last_run_at=now, total_run_count=F('total_run_count') + 1
        )
        _fired[row.id] = now
        log.debug('firing %s', row.task)
        background._run(task, *json.loads(row.args or '[]'), **json.loads(row.kwargs or '{}'))


def _loop():
    if _stop.wait(FIRST_PASS_SECONDS):
        return
    tasks = None
    while True:
        try:
            tasks = tasks or registry()
            tick(timezone.now(), tasks)
        except Exception:
            # Anything: a locked or missing database, a bad row. The next pass tries again.
            log.exception('scheduler pass failed')
        finally:
            connections.close_all()
        if _stop.wait(TICK_SECONDS):
            return


def start():
    global _thread
    if settings.BACKGROUND_BACKEND != 'threads':
        raise ImproperlyConfigured(
            f'core.scheduler is the desktop profile only (BACKGROUND_BACKEND='
            f'{settings.BACKGROUND_BACKEND!r}); the hosted profile runs celery beat.'
        )
    with _lock:
        if _thread is not None:
            raise RuntimeError('core.scheduler is already running in this process')
        _stop.clear()
        _thread = threading.Thread(target=_loop, name='varic-scheduler', daemon=True)
        _thread.start()
    log.info(
        'scheduler started (pid %d): first pass in %ds, then every %ds',
        os.getpid(),
        FIRST_PASS_SECONDS,
        TICK_SECONDS,
    )


def stop():
    """Ask the loop to end after the task it is in. Does not wait: the thread is a daemon."""
    _stop.set()
