"""Did a child die for memory, or fail?

A check the kernel killed for memory says nothing about the ticket's code, and blaming the
ticket for it runs fix attempts and then deletes its committed branch. So a killed check is an
honest skip, like a timed-out one (`gates._build_gate`); a killed agent CLI ends its ticket
with that reason (`runtime/supervise.py`). A leaf: imports nothing of the runner.

Measured on a box (systemd 249, OOMPolicy=continue): node OOM-killed under `npm run build`
makes npm exit 137; a process run directly reads -9. Nothing else counts -- not the runner's
cgroup kill counter, which every lane shares, and not V8's "JavaScript heap out of memory",
which a regression can cause and so stays a real, baselined failure.
"""

from __future__ import annotations

import os
import subprocess

KILLED = (-9, 137)


def run(argv, **kw) -> tuple:
    """`subprocess.run(argv, **kw)` and whether the kernel killed it. Every process `gates.py`
    starts goes through here (`tests/test_oomcheck.py` holds it to that)."""
    proc = subprocess.run(argv, **kw)
    return proc, proc.returncode in KILLED


def memory_limit(proc_cgroup: str = '/proc/self/cgroup', root: str = '/sys/fs/cgroup') -> str:
    """The tightest `memory.max` over the runner's cgroup and its parents (a box's runner unit
    and its slice), as '10G' / '768M'; '' when there is none or no cgroup v2 to read."""
    try:
        with open(proc_cgroup) as fh:
            path = next(ln[3:].strip() for ln in fh if ln.startswith('0::')).strip('/')
    except (OSError, StopIteration):
        return ''
    caps = []
    while path:
        try:
            with open(os.path.join(root, path, 'memory.max')) as fh:
                raw = fh.read().strip()
        except OSError:
            raw = ''
        if raw.isdigit():
            caps.append(int(raw))
        path = os.path.dirname(path)
    if not caps:
        return ''
    n = min(caps)
    for unit, size in (('G', 1024**3), ('M', 1024**2)):
        if n >= size:
            return f'{round(n / size, 1):g}{unit}'
    return f'{n}B'
