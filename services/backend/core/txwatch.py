"""A tripwire for the desktop profile's one real hazard: a transaction held open too long.

SQLite has one writer, and the desktop profile takes the write lock at BEGIN
(`transaction_mode: IMMEDIATE`, see `settings_desktop`). So an `atomic()` block held
across something slow — a model call, a subprocess, a network read — stops every other
write in the app until it ends, and after 30 seconds those writes fail. This names the
block while it is still open: one WARNING per hold, with the holder's stack at that
moment, once it has been open `THRESHOLD` seconds.

STARTED IN EXACTLY ONE PLACE: `config/gunicorn_desktop.py`'s `post_worker_init`, like the
scheduler. Not from `AppConfig.ready()`: `manage.py test` wraps every test class in one
long transaction and `migrate` wraps every migration, and neither is a bug. Nothing is
patched and no thread exists in any process but the server. `start()` refuses any
database but SQLite — on Postgres an open transaction blocks nobody by merely existing.

COST. `atomic()` gains one dict write on entry and one dict pop on exit, for the
OUTERMOST block only; no clock read past the first, no stack walk, no logging. The stack
is taken by the watch thread, once a second, only for a hold already over the threshold.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_txwatch
"""

import logging
import sys
import threading
import time
import traceback

from django.core.exceptions import ImproperlyConfigured
from django.db import connection, transaction

log = logging.getLogger('varic.txwatch')

THRESHOLD = 2.0
TICK = 1.0

_held = {}  # thread ident -> [monotonic time the outermost atomic() was entered, reported]
_original = None  # (Atomic.__enter__, Atomic.__exit__) while installed
_thread = None
_stop = threading.Event()


def _enter(self):
    outermost = not transaction.get_connection(self.using).in_atomic_block
    _original[0](self)
    # Stamped after the real entry returns: under IMMEDIATE that is when the write lock
    # is held. A thread still waiting for the lock is a victim, not the holder.
    if outermost:
        _held[threading.get_ident()] = [time.monotonic(), False]


def _exit(self, exc_type, exc_value, tb):
    try:
        return _original[1](self, exc_type, exc_value, tb)
    finally:
        if not transaction.get_connection(self.using).in_atomic_block:
            entry = _held.pop(threading.get_ident(), None)
            if entry is not None and entry[1]:
                log.warning(
                    'the transaction on thread %s ended after %.1fs',
                    threading.current_thread().name,
                    time.monotonic() - entry[0],
                )


def overdue(now, held, threshold=THRESHOLD):
    """`[(ident, seconds)]` for each hold over the threshold not yet reported, marking it
    reported. Pure but for that mark: no clock, no frames."""
    out = []
    for ident, entry in list(held.items()):
        if not entry[1] and now - entry[0] >= threshold:
            entry[1] = True
            out.append((ident, now - entry[0]))
    return out


def report(due, frames, names):
    for ident, seconds in due:
        frame = frames.get(ident)
        stack = ''.join(traceback.format_stack(frame)) if frame is not None else '(thread gone)\n'
        log.warning(
            'a transaction has been open for %.1fs on thread %s. Every other write in the '
            'app waits until it ends. It is here now:\n%s',
            seconds,
            names.get(ident, ident),
            stack.rstrip(),
        )


def _loop():
    while not _stop.wait(TICK):
        due = overdue(time.monotonic(), _held)
        if due:
            report(due, sys._current_frames(), {t.ident: t.name for t in threading.enumerate()})


def start():
    global _original, _thread
    if connection.vendor != 'sqlite':
        raise ImproperlyConfigured(
            f'core.txwatch is for the SQLite desktop profile, not {connection.vendor!r}.'
        )
    if _original is not None:
        raise RuntimeError('core.txwatch is already running in this process')
    _original = (transaction.Atomic.__enter__, transaction.Atomic.__exit__)
    transaction.Atomic.__enter__ = _enter
    transaction.Atomic.__exit__ = _exit
    _stop.clear()
    _thread = threading.Thread(target=_loop, name='varic-txwatch', daemon=True)
    _thread.start()


def stop():
    """Undo `start()`: the original `atomic()` back, the watch thread asked to end."""
    global _original
    _stop.set()
    if _original is not None:
        transaction.Atomic.__enter__, transaction.Atomic.__exit__ = _original
        _original = None
    _held.clear()
