"""Which branch setup runs on, and whether it is a stale one (R744).

A project once pointed at `main` -- a branch nobody had touched for two years -- while the
repository's default was `master`, and setup spent a hundred commands on Python 3.9 and pandas
1.2 that production stopped running long ago. The box records the branch, commit and commit
date it checked out, and the remote default branch's head (`host_agent.branch_info`); this
module turns that into what the agent and the person are told.

`b` is a dict: `name`, `commit`, `date` (unix seconds), `default`, `default_commit`,
`default_date`. Any key may be missing: a folder with no remote has no default.

Stdlib leaf, shared by both planes.
"""

from __future__ import annotations

import re
import time

#: A setup branch this much older than the default branch's head, and not the default, is
#: disclosed up front and in a stop.
STALE_DAYS = 30
_DAY = 86400


def _name(v) -> str:
    s = str(v or '')
    return s if re.fullmatch(r'[\w./+-]{1,200}', s) else ''


def _ts(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _when(ts: int, now: float) -> str:
    days = int((now - ts) // _DAY)
    if days <= 0:
        return 'today'
    if days == 1:
        return 'yesterday'
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


def _date(ts: int) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


def stale(b: dict | None) -> bool:
    """Not the default branch, and more than STALE_DAYS older than its head."""
    b = b or {}
    name, default = _name(b.get('name')), _name(b.get('default'))
    date, ddate = _ts(b.get('date')), _ts(b.get('default_date'))
    return bool(name and default and name != default and date and ddate) and (
        ddate - date > STALE_DAYS * _DAY
    )


def line(b: dict | None, now: float | None = None) -> str:
    """The first status line of a run on a stale branch, '' otherwise: "Setting up `main`
    @abc1234 (last change 2025-01-27). The repository's default branch is `master` (changed
    today)."""
    if not stale(b):
        return ''
    now = time.time() if now is None else now
    sha = str(b.get('commit') or '')[:7]
    at = f' @{sha}' if re.fullmatch(r'[0-9a-f]{7}', sha) else ''
    changed = _when(_ts(b['default_date']), now)
    changed = (
        f'changed {changed}' if changed in ('today', 'yesterday') else f'last change {changed}'
    )
    return (
        f'Setting up `{_name(b["name"])}`{at} (last change {_date(_ts(b["date"]))}). The '
        f"repository's default branch is `{_name(b['default'])}` ({changed})."
    )


def difference(b: dict | None, now: float | None = None) -> str:
    """The branch line of a stop report's "what is different here", '' when it is not stale."""
    said = line(b, now)
    return said[:1].lower() + said[1:] if said else ''


def facts_block(b: dict | None, now: float | None = None) -> str:
    """What the agent is told about the branch. '' when the branch is not known."""
    b = b or {}
    name = _name(b.get('name'))
    if not name:
        return ''
    sha = str(b.get('commit') or '')[:7]
    date = _ts(b.get('date'))
    head = f'Setup runs on branch `{name}`' + (f' @{sha}' if sha else '')
    head += f' (last change {_date(date)}).' if date else '.'
    if not stale(b):
        return f'## Branch\n{head}'
    return (
        f'## Branch\n{line(b, now)}\n'
        f'This branch is {(_ts(b["default_date"]) - date) // _DAY} days behind the default '
        'branch: its version files, dependencies and deploy files may not be what production '
        'runs. If setup fails on something old (a runtime, a pinned dependency), say in your '
        'stop report that the branch may be the cause.'
    )
