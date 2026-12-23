"""Ops console API — a staff-scoped, all-projects, READ-ONLY view over the work plane: boxes
and host work, in `boxes.py`.

`tests/test_boundary.py` holds the namespace to GET-only. The auth boundary is fail-closed:
staff session only, never a bearer token.
"""

from ninja import Router

from .auth import StaffSessionAuth

router = Router(auth=StaffSessionAuth())


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


from . import boxes  # noqa: E402, F401  -- registers /boxes and /host-work on `router`
