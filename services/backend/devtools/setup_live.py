"""What setup is doing right now, said with no model (R733).

The box posts `setup_engine.live.snapshot` on every beat and the unit keeps the latest
(`HostWork.live_status`, stamped `at`). `/setup/status/` serves it to a polling tab, the stream
sends it when it changes, and a typed status question -- a SHORT status-shaped message, nothing
else -- is answered from it here, at once: both sides go in the transcript, the box never hears
it, and the 202 carries the reply. Anything longer goes to the agent as before.

A plain module, for `setup_store.py`'s reason: no ninja here.
"""

from __future__ import annotations

import re
import time

from django.utils import timezone

from setup_core import transcript as tx

from . import setup_follow
from .models import ProjectSetupRecipe

#: Exactly these, after lowercasing and dropping punctuation: "status of the db is broken" is an
#: instruction, and only the agent can read one. No bare "update" or "progress": either is a
#: likely answer to a question setup asked. And while one is open nothing is taken (`asked`).
_ASKED = frozenset(
    {
        'status',
        'whats the status',
        'what is the status',
        'status update',
        'where are you',
        'hows it going',
        'how is it going',
        'any update',
    }
)

UNREADABLE = "I can't read setup's state right now. Try again in a moment."
QUEUED = 'Setup is queued and has not started yet.'
STARTING = 'Setup is starting. It has not run a command yet.'
#: A snapshot older than this is a box that went quiet, not a state to report.
STALE_S = 60
_LIVE = (tx.WORKING, tx.WAITING)


def asked(text: str, project=None) -> bool:
    """A status question, and no question of setup's is open: then it is the answer."""
    words = re.sub(r"['’]", '', str(text or '').lower())
    if ' '.join(re.sub(r'[^a-z0-9 ]', ' ', words).split()) not in _ASKED:
        return False
    return project is None or not _asks_open(project)


def _asks_open(project) -> bool:
    from . import setup_inbox

    row = ProjectSetupRecipe.objects.filter(project=project).first()
    return bool(tx.pending(setup_inbox.transcript(row)))


def stamped(status: dict) -> dict:
    return {**status, 'at': time.time()}


def view(work) -> dict:
    """The live unit's latest snapshot, or {}."""
    return dict(work.live_status or {}) if work is not None else {}


def seconds(s) -> str:
    """'41s' / '1m 04s', as the page's `formatSeconds` says it."""
    whole = max(0, round(s or 0))
    return f'{whole}s' if whole < 60 else f'{whole // 60}m {whole % 60:02d}s'


def _ago(at) -> str:
    if at is None:
        return ''
    mins = int((timezone.now() - at).total_seconds() // 60)
    if mins < 1:
        return 'just now'
    if mins < 60:
        return f'{mins} minute{"s" if mins != 1 else ""} ago'
    hours = mins // 60
    return f'{hours} hour{"s" if hours != 1 else ""} ago'


def _nothing(project) -> str:
    row = ProjectSetupRecipe.objects.filter(project=project).first()
    if row is None or row.run_ended_at is None:
        return 'Nothing is running.'
    how = 'failed' if row.run_state == ProjectSetupRecipe.RunState.FAILED else 'ended'
    return f'Nothing is running. The last run {how} {_ago(row.run_ended_at)}.'


def reply(project) -> str:
    work = setup_follow.active_unit(project)
    snap = view(work)
    if work is None:
        return _nothing(project)
    if work.state == work.State.QUEUED:
        return ' '.join(filter(None, (QUEUED, str(work.reason or '').strip())))
    if not snap:
        return STARTING
    if time.time() - float(snap.get('at') or 0) > STALE_S:
        return UNREADABLE
    stopping = bool(work.cancel_requested)
    if snap.get('state') not in _LIVE and not stopping:
        return 'Nothing is running. Setup finished its last turn and waits for your next message.'
    elapsed, left = seconds(snap.get('elapsed_s')), snap.get('left_s')
    lead = {tx.WAITING: 'Waiting for your answer, running for '}.get(snap['state'], 'Running for ')
    head = f'Stopping, after {elapsed}' if stopping else f'{lead}{elapsed}'
    if left is not None and not stopping:
        head += ', out of time' if left <= 0 else f', {seconds(left)} left'
    command = str(snap.get('command') or '')
    now = f'Now: running `{command}`.' if command else 'Now: thinking.'
    failed = int(snap.get('failed') or 0)
    last = str(snap.get('last_failed') or '')
    tally = f'{int(snap.get("done") or 0)} done, {failed} failed'
    tally += f' — last failed: `{last}`.' if failed and last else '.'
    n = int(snap.get('questions') or 0)
    asks = f'{n} question{"s" if n != 1 else ""} waiting for you.' if n else 'No questions open.'
    return '\n'.join((f'{head}.', now, tally, asks))


def answer(project, said: str) -> dict:
    """The reply to a status question, kept in the transcript as an exchange."""
    from . import setup_inbox

    text = reply(project)
    setup_inbox.record_frames(
        project, [{'event': 'status_exchange', 'asked': said, 'text': text}], own=True
    )
    return {'status_reply': text}
