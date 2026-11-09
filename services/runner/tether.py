"""`python -m runner.tether <module> [args...]`: run `<module>` as `__main__`, and end it
when the desktop app that started it is gone.

Killing `npm run dev`, its node wrapper and Electron together left the orchestrator and five
runners reparented to launchd, still listening (Run 4). macOS has no parent-death signal, so the
child watches its stdin -- a pipe only the parent holds open: EOF means the parent is gone. It
SIGTERMs itself so the ordinary shutdown runs (uvicorn's, the setup reaper), then SIGKILLs itself
if that has not finished within the desktop supervisor's own grace.

Windows has neither half of that (`_end`): the process and everything it started are ended at
once, by name.

A copy of `orchestrator/tether.py`, which retires with the orchestrator, with one difference
(`_watch`): a child that ends by itself leaves with its own exit status.
"""

from __future__ import annotations

import os
import runpy
import signal
import subprocess
import sys
import threading
import time

#: The supervisor's SIGTERM-to-SIGKILL grace (`apps/desktop/lib/supervisor.js`).
GRACE_S = 5.0
WINDOWS = os.name == 'nt'


def _watch(fd: int) -> None:
    # `os.read` on the descriptor, not `sys.stdin.buffer.read`: a thread blocked inside the
    # buffered reader holds its lock, and an interpreter that then exits BY ITSELF while the
    # parent lives cannot take it at shutdown and aborts -- SIGABRT in place of the exit status
    # (the original, `orchestrator/tether.py`, does this). gunicorn reads that status: a worker
    # that fails to boot must exit 3 for the master to stop instead of starting another.
    while os.read(fd, 65536):
        pass
    _end()


def _end() -> None:
    if WINDOWS:
        # `os.kill` here is TerminateProcess: this one process, at once, no handler run. And
        # what it started (a runner's model CLI, the server's Chromium) would live on -- a
        # Windows child does not die with its parent, and there are no process groups. So the
        # whole tree goes, this process with it, as `host_agent/local.py` `stop` ends its own.
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(os.getpid())], capture_output=True)
        os._exit(1)
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(GRACE_S)
    os._exit(1)


if __name__ == '__main__':
    threading.Thread(target=_watch, args=(sys.stdin.fileno(),), daemon=True, name='tether').start()
    sys.argv = sys.argv[1:]
    runpy.run_module(sys.argv[0], run_name='__main__', alter_sys=True)
