"""Which servers Varic hosts: every module in this package exposing `HOSTED`. Same rule as
`mcp/registry.py` — a scan, no list — and a lookup reads the scan it made."""

from ..discover import discover
from .base import Hosted


def hosted() -> dict[str, Hosted]:
    return discover(__package__, 'HOSTED', Hosted)


def hosted_for(hosted_id: str) -> Hosted | None:
    return hosted().get(hosted_id)


def hosted_ids() -> list[str]:
    return list(hosted())
