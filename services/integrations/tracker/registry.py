"""Which trackers exist: every module in this package exposing `TRACKER` (`discover`)."""

from ..discover import discover
from .base import Tracker


def trackers() -> dict[str, Tracker]:
    """A fresh scan, sorted by id."""
    return discover(__package__, 'TRACKER', Tracker)


def tracker_for(tracker_id: str) -> Tracker | None:
    return trackers().get(tracker_id or '')


def tracker_ids() -> list[str]:
    return list(trackers())
