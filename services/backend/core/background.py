"""The one place a task leaves the request: `background.submit(task, *args, **kwargs)`.

`settings.BACKGROUND_BACKEND` picks how:

- `celery` (hosted): `task.delay(*args, **kwargs)` and nothing else. No `on_commit` is
  added here, so a caller that needs the enqueue to wait for its commit keeps its own
  `transaction.on_commit(...)` wrapper, exactly as before this module existed.
- `threads` (desktop, no broker and no worker): the task runs on a four-thread pool in
  this process, submitted through `transaction.on_commit` — immediately when the caller
  holds no transaction, after the outermost commit when it does, never after a rollback.
  It is never run in the caller's transaction or on the caller's connection.

`core/tests/test_no_direct_enqueue.py` keeps every other module from calling `.delay(`
or `.apply_async(` itself.

WHAT A TASK IS HERE. A celery `shared_task` object is callable, and calling it runs the
function in the calling thread; that is all the threads backend does. So there is no
retry, no `self.request`, no result and no countdown: a task declared `bind=True`, or one
that calls `self.retry`, does not work on this backend. None exists today. A task that
raises is logged and its ledger row says `failed`.

THE LEDGER (threads only). Every submitted task gets a `core.BackgroundJob` row: `queued`
when submitted, `running` when a pool thread takes it, then `done` or `failed`. The pool
is memory and dies with the process; the row is what the next boot reads to settle what
that process was holding (`core/boot_sweep.py` has the per-task policy).

WHO WRITES THE `queued` ROW, and why there are two answers:
- The caller is inside `atomic()`: the row is inserted in the caller's transaction. It
  commits or rolls back with the caller's own writes (an outbox), and the caller already
  holds SQLite's one write lock, so the insert waits for nothing.
- The caller holds no transaction: the row is inserted by the one `varic-ledger` thread,
  which then hands the task to the pool. The request thread writes nothing — a webhook
  that only reads must not start queueing behind the write lock because it enqueued.
  The cost is a few milliseconds in which the task exists only in memory. If that insert
  fails the task still runs, unrecorded, and the failure is logged.

`boot_id()` is a random id minted once per process. A row carrying another process's id
belongs to a process that is gone: `config/gunicorn_desktop.py` allows one server per
data folder (`server.lock`), with one worker.

RETENTION. A finished row is kept `RETENTION` (7 days) and then deleted: by every job
that finishes after it (one indexed DELETE) and by the boot sweep.

TESTS. Call sites use `background.submit(...)` through the module, so
`patch('core.background.submit')` is the one address that pins an enqueue on either
profile. Under `celery`, patching the task's `.delay` still works as it always did. Under
`threads`, a `django.test.TestCase` wraps each test in a transaction that never commits,
so a submitted task is never run and `.delay` is never called: assert on `submit`, or use
`captureOnCommitCallbacks()`. A test that needs the task to really run must be a
`TransactionTestCase` and call `background.shutdown(wait=True)` to wait for it — the task
has its own connection and cannot see uncommitted rows.
"""

import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, connection, connections, transaction
from django.db.models import F
from django.utils import timezone

from .models import BackgroundJob

log = logging.getLogger('varic.background')

WORKERS = 4
QUEUE_WARN = 16
SLOW_SECONDS = 60
RETENTION = timedelta(days=7)
ERROR_CHARS = 2000

_lock = threading.Lock()
_pool = None
_ledger = None
_boot = None  # (pid, id): keyed on the pid so a forked child is never its parent


def boot_id() -> str:
    global _boot
    pid = os.getpid()
    with _lock:
        if _boot is None or _boot[0] != pid:
            _boot = (pid, uuid.uuid4().hex)
        return _boot[1]


def task_name(task) -> str:
    return getattr(task, 'name', None) or getattr(task, '__name__', repr(task))


def submit(task, *args, **kwargs):
    backend = settings.BACKGROUND_BACKEND
    if backend == 'celery':
        task.delay(*args, **kwargs)
    elif backend == 'threads':
        if connection.in_atomic_block:
            job_id = _record(task, args, kwargs)
            transaction.on_commit(lambda: enqueue(job_id, task, args, kwargs))
        else:
            _executor('ledger').submit(_record_then_enqueue, task, args, kwargs)
    else:
        raise ValueError(f'BACKGROUND_BACKEND={backend!r}: expected celery or threads')


def shutdown(wait=False):
    """Stop the pool. `wait=False` drops what is queued and returns at once; tasks already
    running are not interrupted. `wait=True` runs everything queued to the end first. The
    next `submit` starts a fresh pool."""
    global _pool, _ledger
    # The ledger thread first, and the pool looked up only after it has stopped: what it
    # holds has not reached the pool yet, and handing it over may be what creates the pool.
    with _lock:
        ledger, _ledger = _ledger, None
    if ledger is not None:
        ledger.shutdown(wait=wait, cancel_futures=not wait)
    with _lock:
        pool, _pool = _pool, None
    if pool is not None:
        pool.shutdown(wait=wait, cancel_futures=not wait)


def prune(now) -> int:
    deleted, _ = BackgroundJob.objects.filter(
        state__in=(BackgroundJob.State.DONE, BackgroundJob.State.FAILED),
        finished_at__lt=now - RETENTION,
    ).delete()
    return deleted


def enqueue(job_id, task, args, kwargs):
    """Hand a task to the pool. `job_id` is its `queued` ledger row, or None for a task
    that runs unrecorded. Also the boot sweep's way to re-drive a row."""
    pool = _executor('pool')
    pool.submit(_run_job, job_id, task, args, kwargs)
    # The task is already submitted, so this read must not be able to fail the request:
    # `_work_queue` is the executor's private attribute and only feeds a log line.
    backlog = getattr(pool, '_work_queue', None)
    queued = backlog.qsize() if backlog is not None else 0
    if queued > QUEUE_WARN:
        log.warning('background queue is %d deep (%d workers)', queued, WORKERS)


def _executor(which):
    global _pool, _ledger
    with _lock:
        if which == 'pool':
            if _pool is None:
                _pool = ThreadPoolExecutor(WORKERS, thread_name_prefix='varic-bg')
            return _pool
        if _ledger is None:
            _ledger = ThreadPoolExecutor(1, thread_name_prefix='varic-ledger')
        return _ledger


def _record(task, args, kwargs):
    """Insert the `queued` row; its id, or None when the arguments are not JSON (the task
    then runs unrecorded: nothing could re-drive it from a row anyway)."""
    try:
        json.dumps([args, kwargs])
    except TypeError:
        log.warning('task %s has arguments that are not JSON; not recorded', task_name(task))
        return None
    return BackgroundJob.objects.create(
        task=task_name(task), args=list(args), kwargs=kwargs, boot_id=boot_id()
    ).pk


def _record_then_enqueue(task, args, kwargs):
    job_id = None
    try:
        job_id = _record(task, args, kwargs)
    except Exception:
        log.exception('task %s could not be recorded; running it unrecorded', task_name(task))
    finally:
        connections.close_all()
    enqueue(job_id, task, args, kwargs)


def _run_job(job_id, task, args, kwargs):
    """The pool's entry point: stamp the row `running`, run the task, stamp the outcome.
    Never raises. A row that is not `queued` any more is not run: that conditional UPDATE
    is what keeps a re-driven job from running twice."""
    try:
        if job_id is None:
            _call(task, args, kwargs)
            return
        took = BackgroundJob.objects.filter(pk=job_id, state=BackgroundJob.State.QUEUED).update(
            state=BackgroundJob.State.RUNNING,
            boot_id=boot_id(),
            attempts=F('attempts') + 1,
            started_at=timezone.now(),
            updated_at=timezone.now(),
        )
        if not took:
            log.warning('job %s (%s) is not queued; not run', job_id, task_name(task))
            return
        error = _call(task, args, kwargs)
        now = timezone.now()
        BackgroundJob.objects.filter(pk=job_id).update(
            state=BackgroundJob.State.FAILED if error else BackgroundJob.State.DONE,
            error=(error or '')[:ERROR_CHARS],
            finished_at=now,
            updated_at=now,
        )
        prune(now)
    except Exception:
        # The ledger write, not the task (`_call` never raises). Logged, never swallowed:
        # a row left `queued` or `running` is settled by the next boot's sweep.
        log.exception('ledger write for job %s (%s) failed', job_id, task_name(task))
    finally:
        connections.close_all()


def _run(task, *args, **kwargs):
    """Run `task(*args, **kwargs)` on the current thread with its own database connection.
    Never raises: a failure is logged with its traceback. Returns True when the task
    returned, False when it raised. The scheduler's entry point; no ledger row."""
    return _call(task, args, kwargs) is None


def _call(task, args, kwargs):
    """None when the task returned, else `'ExcType: message'`."""
    name = task_name(task)
    thread = threading.current_thread().name
    started = time.monotonic()
    close_old_connections()
    try:
        if connection.in_atomic_block:
            raise RuntimeError('background task started inside a transaction')
        task(*args, **kwargs)
    except Exception as exc:
        log.exception('[%s] task %s failed after %.2fs', thread, name, time.monotonic() - started)
        return f'{type(exc).__name__}: {exc}'
    finally:
        connections.close_all()
    took = time.monotonic() - started
    level = logging.WARNING if took > SLOW_SECONDS else logging.DEBUG
    log.log(level, '[%s] task %s done in %.2fs', thread, name, took)
    return None
