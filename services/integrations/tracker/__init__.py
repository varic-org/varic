"""Issue trackers — one file each, discovered, never listed (the MCP-preset rule).

ADDING A TRACKER IS ONE FILE. Drop `<id>.py` here exposing `TRACKER = Tracker(...)` and it is
registered. A tracker offers at most five operations — `get`, `create`, `create_child`,
`comment`, `scopes` — and an operation it leaves out is a capability it does not have. There
is no search and no status change, here or anywhere: Varic reads the issue a person names,
creates the one they ask for, and says where the pull request is. `scopes` lists the places a
new ticket may go (Jira's projects), never issues. Nothing outside this folder compares
a tracker id (`tests/test_contract.py`); it asks the `Tracker` instead.
"""

from .base import OPS, Issue, Scope, Tracker, TrackerError
from .registry import tracker_for, tracker_ids, trackers

__all__ = [
    'OPS',
    'Issue',
    'Scope',
    'Tracker',
    'TrackerError',
    'tracker_for',
    'tracker_ids',
    'trackers',
]
