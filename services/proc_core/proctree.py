"""What the runner started ends when the runner ends.

The runner used to die on SIGTERM with nothing said to its children: the model CLI of a ticket
in flight (and whatever that had started) was reparented to init and went on editing the
user's folder after the app had quit (QA, 2026-10-05).

ONE mechanism for every child, however it was spawned (`subprocess.run`, `Popen`, its own
session or not): at the end -- SIGTERM, SIGINT, SIGHUP, or an ordinary exit -- the runner lists
its descendants and hands the list to a reaper process, then ends exactly as it did before
(by the same signal, at once). The reaper waits for the runner to be gone, sends SIGTERM,
and SIGKILLs what is left after `GRACE_S`.

WHY A SEPARATE PROCESS, NOT A LOOP IN THE HANDLER. Cells run on worker threads. A handler that
killed the children and then waited would leave those threads running through the grace, and
they would report the ticket of a killed CLI as failed. A stop must leave the job as it always
has: unreported, for the lease to return. So the runner is dead before any child is signalled.

SIGKILL of the runner runs none of this. Nothing in-process can; see docs/RUNNER_SETUP.md.

None of it runs on Windows either (`install`): there is no signal to handle and no process
group there. What ends the runner ends its whole tree instead (`taskkill /T`, from
`proc_core/tether.py` and the desktop supervisor).
"""

from __future__ import annotations

import atexit
import os
import signal
import subprocess
import sys
import time

GRACE_S = 2.0
# By name: Windows has no SIGHUP, and this module is imported there.
_SIGNALS = tuple(
    getattr(signal, name) for name in ('SIGTERM', 'SIGINT', 'SIGHUP') if hasattr(signal, name)
)


def _table() -> list[tuple[int, int, int]]:
    """(pid, ppid, pgid) of every process."""
    if os.path.isdir('/proc/self'):
        rows = []
        for name in os.listdir('/proc'):
            if name.isdigit():
                try:
                    with open(f'/proc/{name}/stat') as fh:
                        after = fh.read().rsplit(')', 1)[1].split()
                except (OSError, IndexError):
                    continue  # ended while we were reading
                rows.append((int(name), int(after[1]), int(after[2])))
        return rows
    ps = subprocess.Popen(
        ['/bin/ps', '-A', '-o', 'pid=,ppid=,pgid='], stdout=subprocess.PIPE, text=True
    )
    rows = [tuple(int(v) for v in line.split()) for line in ps.communicate()[0].splitlines()]
    return [row for row in rows if row and row[0] != ps.pid]


def tree(root: int) -> tuple[list[int], list[int]]:
    """Every process `root` started, and the process groups one of them (or `root`) leads.

    A group is listed whole: a grandchild whose parent already exited is no longer a
    descendant, but it is still in its group.
    """
    rows = _table()
    kids: dict[int, list[int]] = {}
    for pid, ppid, _ in rows:
        kids.setdefault(ppid, []).append(pid)
    found: set[int] = set()
    stack = [root]
    while stack:
        for pid in kids.get(stack.pop(), ()):
            if pid not in found:
                found.add(pid)
                stack.append(pid)
    groups = {pgid for pid, _, pgid in rows if pid == pgid and (pid in found or pid == root)}
    found |= {pid for pid, _, pgid in rows if pgid in groups}
    return sorted(found - {root, os.getpid()}), sorted(groups)


def release() -> None:
    """Hand everything this process started to a reaper that outlives it."""
    pids, groups = tree(os.getpid())
    if not pids:
        return
    subprocess.Popen(
        [
            sys.executable,
            '-I',
            os.path.abspath(__file__),
            str(os.getpid()),
            ','.join(map(str, groups)),
            *map(str, pids),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # not in a group it is about to signal
    )


def _on_signal(signum, _frame) -> None:
    for sig in _SIGNALS:
        signal.signal(sig, signal.SIG_IGN)  # the tether and the supervisor both send one
    release()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)  # end as an unhandled signal does: same status, no cleanup


def install() -> None:
    """Main thread only. Nothing is printed from the handler: it may have interrupted a
    write that holds the stdout tee's lock."""
    if os.name == 'nt':
        return
    for sig in _SIGNALS:
        signal.signal(sig, _on_signal)
    atexit.register(release)


def _send(pids, sig) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass  # already gone


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # Linux: an orphan nobody reaps (a container whose PID 1 never waits) stays a zombie and
    # still answers `kill -0`. It runs nothing; waiting on it would only spend the grace.
    try:
        with open(f'/proc/{pid}/stat') as fh:
            return fh.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except (OSError, IndexError):
        return True  # no /proc (macOS), or it ended while we were reading


def _reap(runner: int, groups: set[int], pids: list[int]) -> None:
    # Our parent IS the runner until it dies (a zombie still answers `kill -0`; this does not).
    deadline = time.monotonic() + GRACE_S
    while os.getppid() == runner and time.monotonic() < deadline:
        time.sleep(0.01)
    _send(pids, signal.SIGTERM)
    deadline = time.monotonic() + GRACE_S
    while time.monotonic() < deadline and any(_alive(p) for p in pids):
        time.sleep(0.05)
    late = {pid for pid, _, pgid in _table() if pgid in groups} if groups else set()
    _send((set(pids) | late) - {os.getpid()}, signal.SIGKILL)


if __name__ == '__main__':
    _reap(
        int(sys.argv[1]),
        {int(g) for g in sys.argv[2].split(',') if g},
        [int(p) for p in sys.argv[3:]],
    )
