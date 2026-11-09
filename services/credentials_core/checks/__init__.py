"""Test server: Varic's own checks against the one model a person names (R552–R554).

`run(Ctx(...))` asks every check in `catalog.ordered()` and returns the report: one row per
check (status, reason, redacted evidence), the roll-up (`verdict`, `blocking`, `warnings`)
and `legacy` — the run as today's `Verdict` fields, byte-compatible for every current
reader. Each `c_*.py` registers its checks on import, imported here so the table is whole.
"""

from . import c_agent, c_connect, c_reply, c_stream, c_tools, c_window  # noqa: F401
from .catalog import ordered
from .context import Ctx
from .engine import NOT_READY, READY, STOPPED_VERDICT, WARNINGS, rollup, run, summary
from .kit import Kit, plain
from .redact import capped


def catalog_rows():
    """The table as a panel lists it before any run: id, title, tier, what it is for."""
    return [
        {
            'id': c.id,
            'title': c.title,
            'tier': c.tier,
            'features': c.features,
            'explain': c.about or c.explain,
        }
        for c in ordered()
    ]


__all__ = [
    'NOT_READY',
    'READY',
    'STOPPED_VERDICT',
    'WARNINGS',
    'Ctx',
    'Kit',
    'capped',
    'catalog_rows',
    'plain',
    'rollup',
    'run',
    'summary',
]
