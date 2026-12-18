"""How big a setup box is, and what the person is told when it runs out of memory.

Sized from the worker every time a box starts (`vm_run.choose`), never from a setting:
  - CPUs: the worker's cores less one, at least 2.
  - Memory, the box's ceiling: the worker's memory less a reserve kept for the worker itself
    (the host agent and its model calls, Docker): 3 GB under Sysbox, where `--memory` is only a
    ceiling, 4 GB for a VM, which holds what it is given, and a VM never above 24 GB.
  - Other work: the ceilings of the worker's other live boxes are taken off first, so two
    setups at once can never together promise more than the worker has; and a box never gets
    more than the memory free right now (MemAvailable) less 1 GB.
  - Learned: a project whose last verified setup peaked at P gets P x 1.5 + 1 GB, never more
    than the rules above allow, never less than 4 GB.
  - Under 4 GB of room (the worker is busy with other setups) there is no box: setup runs in
    the cage, as on a worker under 16 GB.

To the person the box does not exist: they hear how much memory the project needs and the
worker it takes (`short_of_memory`), never a VM, a box, a container or a template.
"""

from __future__ import annotations

import math

GIB = 1 << 30
#: What the worker keeps for itself, by kind of box (`Lima.KIND`, `Sysbox.KIND`).
RESERVE_GB = {'vm': 4, 'sysbox': 3}
MOST_VM_GB = 24
#: Room a box needs at all: a database, a dev server and the agent's commands.
LEAST_GB = 4
#: Memory free right now that a new box leaves alone.
FREE_KEEP_GB = 1
#: Headroom over a project's measured peak.
PEAK_FACTOR = 1.5
PEAK_MARGIN_GB = 1
#: Worker sizes the person is told to pick from.
WORKER_GB = (16, 32, 64, 128, 256)


def cpus(cores: int) -> int:
    return max(2, cores - 1)


def most_gb(kind: str, total: int) -> int:
    """What this worker gives one box with nothing else running on it."""
    gb = int(total // GIB) - RESERVE_GB[kind]
    return min(gb, MOST_VM_GB) if kind == 'vm' else gb


def fit_gb(peak_mb: int) -> int:
    """A box for a project that peaked at `peak_mb`: room for it to do the same again."""
    return max(LEAST_GB, math.ceil(peak_mb * PEAK_FACTOR / 1024) + PEAK_MARGIN_GB)


def memory_gb(kind: str, *, total: int, avail: int = 0, held: int = 0, peak_mb: int = 0) -> int:
    """The box's memory in GB (bytes in): 0 when there is no room for one."""
    room = min(most_gb(kind, total), int((total - held) // GIB) - RESERVE_GB[kind])
    if avail:
        room = min(room, int(avail // GIB) - FREE_KEEP_GB)
    if peak_mb:
        room = min(room, fit_gb(peak_mb))
    return room if room >= LEAST_GB else 0


def worker_for(need_gb: int, kind: str) -> int:
    """The smallest common worker size whose box holds `need_gb`."""
    for size in WORKER_GB:
        if size - 1 - RESERVE_GB[kind] >= need_gb:
            return size
    return WORKER_GB[-1]


def short_of_memory(limit_gb: int, most: int, kind: str) -> str:
    """What the person hears when the project ran out of memory, in plain numbers."""
    need = math.ceil(limit_gb * PEAK_FACTOR)
    bigger = f'use a worker with at least {worker_for(need, kind)} GB of memory'
    if limit_gb < most:
        then = 'run setup again' if need <= most else f'{bigger}, then run setup again'
        return (
            f'This project ran out of memory at {limit_gb} GB. This worker could give it only '
            f'that much at the time, and up to {most} GB when nothing else runs on it: {then}.'
        )
    return (
        f'This project needs about {need} GB of memory to run; this worker can give it '
        f'{limit_gb} GB. {bigger[0].upper()}{bigger[1:]}, then run setup again.'
    )
