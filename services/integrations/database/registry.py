"""Which engines exist: every module in this package exposing `ENGINE`.

No hand-written list, here or anywhere: adding an engine means dropping a connector into
this folder and nothing else. `ENGINES` is always the
last scan; the accessors rescan (one listdir, cached imports) so a file dropped in is seen
the next time anyone asks.

A lookup reads the scan IT made, never the shared dict. The desktop runs its routes on a
threadpool with a workflow's database node beside them, so two scans overlap — and a lookup
that read `ENGINES` could land between another thread's clear and refill and answer None:
a spurious "engine 'postgres' is not supported yet" on a row that was fine
(`test_registry.ConcurrentScans`). `ENGINES` is kept for readers that want the last scan.
"""

from ..discover import discover
from .base import Engine

ENGINES: dict[str, Engine] = {}


def engines() -> dict[str, Engine]:
    """A fresh scan — the caller's own dict, sorted by id."""
    found = discover(__package__, 'ENGINE', Engine)
    ENGINES.clear()
    ENGINES.update(found)
    return found


def engine_for(engine_id: str) -> Engine | None:
    return engines().get(engine_id)


def engine_ids() -> list[str]:
    return list(engines())
