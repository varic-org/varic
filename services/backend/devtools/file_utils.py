"""Where `.claude` actually is, in both places this backend runs.

The old body was `Path(settings.BASE_DIR).parent / '.claude'`, which was correct when
the app lived at `<repo>/backend`. The 2026-06-24 regroup moved it to
`<repo>/services/backend`, so `BASE_DIR.parent` became `<repo>/services` — a directory
with no `.claude` in it — and this module had ZERO consumers, so nothing noticed.

Two layouts have to be right at once and they disagree about depth:

  host   BASE_DIR = <repo>/services/backend  →  .claude is two levels up
  docker BASE_DIR = /app                     →  .claude/agents is baked AT /app/.claude
                                                (`services/backend/Dockerfile.prod`)

So this searches upward rather than counting levels: a fixed count is right for one of
the two and silently wrong for the other, which is the failure it is replacing.

`get_agents_dir` searches for `.claude/agents` rather than for `.claude` and then
appending, because an EMPTY `.claude` higher up the tree would otherwise win the search
and answer with a directory that holds nothing. What the caller wants is the `.claude`
that has the agents in it; asking for that directly is not a special case, it is the
question.
"""

from pathlib import Path

from django.conf import settings

# Enough to cross `<repo>/services/backend` → `<repo>` with room to spare, and few
# enough that a misconfigured BASE_DIR cannot walk out to `/` and adopt a stray match.
_MAX_ASCENT = 4


def _search_up(relative: str) -> Path | None:
    base = Path(settings.BASE_DIR).resolve()
    for candidate in (base, *base.parents[:_MAX_ASCENT]):
        found = candidate / relative
        if found.is_dir():
            return found
    return None


def get_claude_root() -> Path:
    """The `.claude` directory, or where it would be — never None, so a caller can put
    the path it looked in into an error message."""
    return _search_up('.claude') or Path(settings.BASE_DIR) / '.claude'


def get_agents_dir() -> Path:
    return _search_up('.claude/agents') or get_claude_root() / 'agents'


def get_tickets_dir() -> Path:
    return _search_up('.claude/tickets') or get_claude_root() / 'tickets'
