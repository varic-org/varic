"""Running one command, and stopping it properly. No policy lives here.

Three habits are copied deliberately from code in this repo that already learned them:

* **bytes, not `text=True`** (`llm_core/refscope/git.py`). A `UnicodeDecodeError` is a
  `ValueError`, which an `except (OSError, SubprocessError)` does not catch, and an escaping
  exception on the cloud plane is a 500 for the whole turn. We decode at the edge, with
  `errors='replace'`.
* **`start_new_session=True`**, so the child's pid is its process-group id and a timeout can
  kill the whole tree (`orchestrator/boot_server.py`). A dev server renames its serving child,
  which outlives the leader; killing only the leader orphans the port.
* **kill escalation with a real reap** (`boot_server._kill`): SIGTERM, wait, SIGKILL. A zombie
  answers `killpg(pgid, 0)` successfully, so "still alive" has to mean waited-on, not signalled.

`stdin` is `DEVNULL` unless a step supplies text. An interactive prompt in a setup step is a
step that can never replay, so the executor never answers one.
"""

from __future__ import annotations

import atexit
import contextlib
import os
import re
import signal
import subprocess
import threading
import time
from collections import deque

_TERM_GRACE_S = 3.0
_OUTPUT_RING = 200
#: Output that ends without a newline in one of these words is a program waiting for a person
#: to type. Nothing here can: stdin is closed, so a wait past `PROMPT_S` is the prompt, never
#: progress (`createdb` sat on `Password:` for the whole ten-minute limit).
_PROMPT = re.compile(
    r'(password|passphrase|username|login|token|\[y/n\]|\(y/n\)|\(yes/no\)|\?)\s*:?\s*$', re.I
)
PROMPT_S = 15.0

#: Every service still running. Each sits in its own session, so nothing takes it down with
#: this process: `stop_all` at exit and `reap_on_signals` on SIGTERM/SIGINT do.
_LIVE: set = set()


class Started:
    """A live process plus its drained output. Returned for `service` steps, which keep running."""

    def __init__(self, proc, ring, reader):
        self.proc = proc
        self._ring = ring
        self._reader = reader

    @property
    def pid(self) -> int:
        return self.proc.pid

    def output(self) -> str:
        return ''.join(self._ring)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def exit_code(self):
        """What it exited with, or None while it is still running. Named so a caller does not
        have to reach through to `.proc`, which only a local process has -- a service in a
        container is not a `Popen`."""
        return self.proc.poll()

    def stop(self) -> None:
        stop_group(self.proc)
        _LIVE.discard(self)


def _drain(stream, ring) -> None:
    try:
        for chunk in iter(lambda: stream.readline(), b''):
            ring.append(chunk.decode('utf-8', 'replace'))
    except (ValueError, OSError):
        pass
    finally:
        with contextlib.suppress(Exception):
            stream.close()


def _watch(stream, ring, seen) -> None:
    """`_drain` for a command being waited on: chunks as they arrive, so a prompt that never
    ends its line is seen (`seen['tail']`) along with when anything last arrived."""
    pending = b''
    try:
        for chunk in iter(lambda: stream.read1(65536), b''):
            seen['at'] = time.monotonic()
            *lines, pending = (pending + chunk).split(b'\n')
            ring.extend((ln + b'\n').decode('utf-8', 'replace') for ln in lines)
            seen['tail'] = pending[-200:].decode('utf-8', 'replace')
    except (ValueError, OSError):
        pass
    finally:
        if pending:
            ring.append(pending.decode('utf-8', 'replace'))
        with contextlib.suppress(Exception):
            stream.close()


def _stalled(seen: dict, idle_s: float) -> str:
    """'input' when it waits on a prompt, 'idle' when it has printed nothing for `idle_s`."""
    quiet = time.monotonic() - seen['at']
    if quiet >= PROMPT_S and seen['tail'].strip() and _PROMPT.search(seen['tail']):
        return 'input'
    return 'idle' if idle_s and quiet >= idle_s else ''


def stop_group(proc) -> None:
    """SIGTERM the group, reap, then SIGKILL what is left. Never raises."""
    if proc is None or proc.poll() is not None:
        with contextlib.suppress(Exception):
            proc.wait(timeout=0.2)
        return
    pgid = proc.pid
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + _TERM_GRACE_S
    while time.monotonic() < deadline:
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=0.25)
            break
    if proc.poll() is None:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(pgid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=2)


def _popen(argv: list, cwd: str, env: dict, stdin_text: str):
    return subprocess.Popen(
        [str(a) for a in argv],
        cwd=cwd or None,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL,
        start_new_session=True,
    )


def run_once(
    argv: list,
    *,
    cwd: str = '',
    env: dict | None = None,
    stdin_text: str = '',
    timeout_s: float = 300.0,
    cancel=None,
    keep: int = _OUTPUT_RING,
    idle_s: float = 0.0,
) -> dict:
    """Run to completion. Returns a dict; raises only for a programming error, never for a
    command that merely failed — a failed command is an outcome the caller reports. `cancel`
    (an Event): the person pressed Stop, so the command's whole group is taken down now rather
    than waited out -- an `npm run build` held a Stop for a minute. `keep`: how many lines of
    output are kept, from the end; a probe whose whole output is read as data asks for more.
    `idle_s`: stop it after this long with no output at all (0: never) -- `timeout_s` is then
    only the hard cap, so a slow install that is still printing is never cut off. A command
    waiting on a typed answer is stopped after `PROMPT_S` either way; `stalled` says which."""
    if isinstance(argv, str):
        raise TypeError('argv must be a list; a string would be handed to a shell')
    env = dict(env or os.environ)
    ring = deque(maxlen=keep)
    started = time.monotonic()
    try:
        proc = _popen(argv, cwd, env, stdin_text)
    except (OSError, ValueError) as exc:
        return {
            'exit_code': None,
            'timed_out': False,
            'duration_s': 0.0,
            'output': f'{argv[0]} could not start: {exc}',
            'start_error': True,
        }
    seen = {'at': started, 'tail': ''}
    reader = threading.Thread(target=_watch, args=(proc.stdout, ring, seen), daemon=True)
    reader.start()
    if stdin_text:
        with contextlib.suppress(OSError, ValueError):
            proc.stdin.write(stdin_text.encode('utf-8'))
            proc.stdin.close()
    timed_out, stalled = False, ''
    end = started + timeout_s
    while proc.poll() is None:
        if cancel is not None and cancel.is_set():
            stop_group(proc)
            break
        left = end - time.monotonic()
        stalled = '' if stdin_text else _stalled(seen, idle_s)
        if left <= 0 or stalled:
            timed_out = True
            stop_group(proc)
            break
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=min(0.25, left))
    reader.join(timeout=1.0)
    return {
        'exit_code': proc.returncode,
        'timed_out': timed_out,
        'duration_s': round(time.monotonic() - started, 2),
        'output': ''.join(ring),
        'start_error': False,
        'stalled': stalled,
    }


def start_service(argv: list, *, cwd: str = '', env: dict | None = None) -> Started:
    """Start something that is meant to keep running. The caller owns stopping it."""
    if isinstance(argv, str):
        raise TypeError('argv must be a list; a string would be handed to a shell')
    env = dict(env or os.environ)
    ring = deque(maxlen=_OUTPUT_RING)
    proc = _popen(argv, cwd, env, '')
    reader = threading.Thread(target=_drain, args=(proc.stdout, ring), daemon=True)
    reader.start()
    started = Started(proc, ring, reader)
    _LIVE.add(started)
    return started


def stop_all() -> None:
    """Stop every service this process started and has not stopped. Never raises."""
    for started in list(_LIVE):
        started.stop()


def _term_all() -> None:
    """SIGTERM every live service's group WITHOUT waiting: safe inside a signal handler."""
    for started in list(_LIVE):
        if started.proc.poll() is None:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(started.proc.pid, signal.SIGTERM)


def _kill_all_later(after: float = _TERM_GRACE_S) -> None:
    """SIGKILL, after the TERM grace, whatever `_term_all` did not end. A daemon thread: a
    process that dies sooner takes it along, and one that lingers (uvicorn waiting on open
    streams until the desktop's SIGKILL) no longer orphans a service holding its port."""
    procs = [s.proc for s in list(_LIVE) if s.proc.poll() is None]

    def later():
        time.sleep(after)
        for p in procs:
            if p.poll() is None:
                with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                    os.killpg(p.pid, signal.SIGKILL)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=2)

    if procs:
        threading.Thread(target=later, daemon=True, name='setup-kill-later').start()


def reap_on_signals(signals=(signal.SIGTERM, signal.SIGINT), also=None) -> None:
    """Chain a handler that takes the services down first, then does whatever was there before
    (uvicorn's graceful exit, or the default death, which runs no `atexit`). Main thread only.
    `also` runs on its own thread at the signal: what else must let go so shutdown can finish
    (a live setup conversation holds its stream open, and uvicorn waits on it)."""
    for sig in signals:
        prev = signal.getsignal(sig)

        def handler(signum, frame, prev=prev):
            _term_all()
            _kill_all_later()
            if also is not None:
                threading.Thread(target=also, daemon=True, name='setup-let-go').start()
            if callable(prev):
                prev(signum, frame)
            elif prev != signal.SIG_IGN:
                signal.signal(signum, signal.SIG_DFL)
                os.kill(os.getpid(), signum)

        signal.signal(sig, handler)


atexit.register(stop_all)
