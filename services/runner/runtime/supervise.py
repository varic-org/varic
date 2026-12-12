"""The one loop every adapter streams a model CLI through, and the three ways it ends one.

A CLI that is working prints. Three things used to leave a ticket "In Progress" with a
process nobody was waiting on, and each is a reason to stop the child here:

  stopped    the person asked (`scope`, set by the cell's stop watcher).
  timeout    no line for `no_progress_seconds()`: a vendor that stopped answering, on
             any runtime. claude's longest silent tool call is its 10-minute Bash
             ceiling, so the default window is 15.
  infra      the adapter's `watch` says the model is stuck repeating itself
             (`degenerate.Watch`, pi).

All three kill the CLI's whole process tree and raise `RunInterrupted`, which carries the
lines printed so far. Commits the CLI already made are on the branch and stay there.

  oom        the CLI came back SIGKILLed (`oomcheck.KILLED`) and nothing here ended it: the
             kernel's OOM killer, which the runner now survives (OOMPolicy=continue). Ended
             the same way, so the ticket blocks once, with the reason, its commits kept --
             never re-rolled into the same wall. Every kill the runner itself makes (the
             three above, a deadline) raises first; its own shutdown signals the CLI only
             after the runner is gone (`proctree`). A person's `kill -9` reads the same.

A wall-clock `timeout` is NOT enforced here unless the adapter passes `deadline_kill`
(pi's). claude and codex keep what they had: the timeout bounds the reap after the
stream closes, a caller's `subprocess.TimeoutExpired` handler means what it meant, and the
CLI stays in the runner's process group (pi asks for its own).

Pure stdlib plus `proctree`. The tests patch `subprocess.Popen` on the module the adapter
names; that is this module's `subprocess` too.
"""

import contextlib
import os
import signal
import subprocess
import threading
import time

try:
    from .. import oomcheck as _oomcheck
    from .. import proctree as _proctree
except ImportError:
    import oomcheck as _oomcheck
    import proctree as _proctree

STOPPED, STALLED, PROVIDER, OOM = 'stopped', 'timeout', 'infra', 'oom'
STOPPED_MESSAGE = 'Stopped by you.'
NO_PROGRESS_DEFAULT_S = 900
POLL_S = 0.25

# chain thread -> the Event its ticket's stop sets. A ticket's stages all run on the
# thread that runs its chain.
_SCOPES: dict = {}


class RunInterrupted(Exception):
    """The CLI was ended on purpose. `kind` is the job's error_kind, `message` the reason
    in words a ticket can show, `lines` what the CLI printed before it was ended."""

    def __init__(self, kind: str, message: str, lines=()):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.lines = list(lines)


def enter(stop_event) -> None:
    """From here on, every CLI this thread streams ends when `stop_event` is set. None
    means there is nothing to listen to."""
    if stop_event is None:
        _SCOPES.pop(threading.get_ident(), None)
    else:
        _SCOPES[threading.get_ident()] = stop_event


def leave() -> None:
    _SCOPES.pop(threading.get_ident(), None)


@contextlib.contextmanager
def scope(stop_event):
    enter(stop_event)
    try:
        yield
    finally:
        leave()


def stop_requested() -> bool:
    event = _SCOPES.get(threading.get_ident())
    return event is not None and event.is_set()


def check() -> None:
    """Raise if this thread's ticket was asked to stop. Called before every spawn, and by
    the chain between stages that swallow a stage's own error."""
    if stop_requested():
        raise RunInterrupted(STOPPED, STOPPED_MESSAGE)


def no_progress_seconds() -> int:
    """VARIC_NO_PROGRESS_S, read at call time. 0 or less turns the watchdog off."""
    raw = os.environ.get('VARIC_NO_PROGRESS_S')
    if raw in (None, ''):
        return NO_PROGRESS_DEFAULT_S
    try:
        return int(raw)
    except ValueError:
        return NO_PROGRESS_DEFAULT_S


def _span(seconds: int) -> str:
    if seconds % 60 == 0:
        minutes = seconds // 60
        return f'{minutes} minute' + ('' if minutes == 1 else 's')
    return f'{seconds} second' + ('' if seconds == 1 else 's')


def kill_tree(proc) -> None:
    """SIGKILL `proc` and everything it started, whatever group or session those are in.
    The CLI is node or a native binary with tool children; killing only it leaves a
    grandchild holding the stdout pipe and the read loop blocked.

    Its GROUP is killed only when `proc` leads one (pi). claude and codex run in the
    runner's own group, and that group is the runner."""
    try:
        pids, groups = _proctree.tree(proc.pid)
    except Exception:  # noqa: BLE001 -- the listing is best effort; the kill below is not
        pids, groups = [], []
    for group in groups:  # led by `proc` or by something it started; never the runner's
        with contextlib.suppress(OSError):
            os.killpg(group, signal.SIGKILL)
    with contextlib.suppress(Exception):  # already gone, or a test double with no real pid
        proc.kill()
    for pid in pids:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def _feed(pipe, text) -> None:
    with contextlib.suppress(OSError, ValueError):  # the child exited or was killed first
        pipe.write(text)
    with contextlib.suppress(OSError, ValueError):
        pipe.close()


def stream(
    cmd,
    *,
    timeout=None,
    deadline_kill=False,
    watch=None,
    what='the CLI',
    keep=None,
    input=None,  # noqa: A002 -- subprocess.run's name for it
    **popen,
):
    """Run `cmd`, echo and collect its lines. Returns `(lines, proc)`.

    Raises `RunInterrupted` for the three endings above, `subprocess.TimeoutExpired` for
    a deadline (`deadline_kill`) or a reap that outlived `timeout`, and whatever `Popen`
    raises. `keep(line)` False: the line is progress, but neither echoed nor collected (pi's
    per-token deltas). `input` is written to the child's stdin from a thread, then closed: a
    prompt larger than a pipe buffer must not wait on a child that is waiting on us. `watch`
    sees every line, a dropped delta included: a stuck model shows in its deltas."""
    check()
    if input is not None:
        popen['stdin'] = subprocess.PIPE
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        **popen,
    )
    if input is not None:
        threading.Thread(target=_feed, args=(proc.stdin, input), daemon=True).start()
    stop_event = _SCOPES.get(threading.get_ident())
    idle_s = no_progress_seconds()
    started = time.monotonic()
    seen = [started]
    ended = []
    done = threading.Event()

    def _monitor():
        while not done.wait(POLL_S):
            now = time.monotonic()
            said = watch.verdict(now) if watch is not None else None
            if stop_event is not None and stop_event.is_set():
                why = (STOPPED, STOPPED_MESSAGE)
            elif deadline_kill and timeout and now - started >= timeout:
                why = ('deadline', '')
            elif said:
                why = (PROVIDER, said)
            elif idle_s > 0 and now - seen[0] >= idle_s:
                why = (
                    STALLED,
                    f'No progress for {_span(idle_s)}: {what} printed nothing in that '
                    'time, so the run was stopped.',
                )
            else:
                continue
            ended.append(why)
            kill_tree(proc)
            return

    monitor = threading.Thread(target=_monitor, daemon=True)
    monitor.start()
    lines = []
    try:
        for line in iter(proc.stdout.readline, ''):
            seen[0] = time.monotonic()
            if watch is not None:
                watch.feed(line, seen[0])
            if keep is not None and not keep(line):
                continue
            print(line, end='', flush=True)
            lines.append(line)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        with contextlib.suppress(Exception):
            proc.wait(timeout=5)  # reap it; don't leave a zombie
        raise
    finally:
        done.set()
        with contextlib.suppress(Exception):
            proc.stdout.close()
    if ended:
        kind, message = ended[0]
        if kind == 'deadline':
            # The exception the capture path raises: one timeout contract for both modes.
            raise subprocess.TimeoutExpired(cmd, timeout, output=''.join(lines))
        raise RunInterrupted(kind, message, lines)
    if proc.returncode in _oomcheck.KILLED:
        limit = _oomcheck.memory_limit()
        raise RunInterrupted(
            OOM,
            'The worker ran out of memory while running this ticket'
            f'{f" (limit {limit})" if limit else ""}, so the system stopped {what}. '
            'Give the worker more memory.',
            lines,
        )
    return lines, proc
