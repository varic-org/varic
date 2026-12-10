"""Following a box's setup run in the frames the laptop's stream emits, and acting on it.

A cloud capture runs on a box, which posts its agent's events on H4 (`host_work.progress`,
numbered `i` as they land). This module turns that unit into the stream the ONE setup client
already parses: `{kind: 'event', ...}` as they happen, then one terminal frame -- the same
frames `orchestrator.web_setup._capture_stream` emits, so Stop, a message typed mid-run and a
`needs_you` ask are the laptop's, not a cloud imitation of them.

A plain module, for `setup_store.py`'s reason: no ninja here, so what the route does and
what a test drives are the same code.

**The watch is bounded, the following is not.** gunicorn runs sync workers under a 300s
timeout and nginx reads SSE for 300s, so one request follows for `WATCH_S` and then ends on a
`follow` frame carrying the body to post next. The client posts it and keeps going on the
same thread -- the person sees one run, and no worker is held past the ceiling.
"""

from __future__ import annotations

import json
import time

from django.db import transaction

from setup_core.frames import steps

from . import host_work, setup_store
from .models import HostWork, ProjectSetupRecipe

State = HostWork.State
RunState = ProjectSetupRecipe.RunState
ACTIVE = (State.QUEUED, State.RUNNING)

#: Keepalive cadence: the client's stall timer resets on any frame.
BEAT_S = 10.0
POLL_S = 0.5

#: How long one request follows before handing over, under both 300s ceilings.
WATCH_S = 240

#: The laptop's words (`orchestrator.web_setup`, `setup_session`), for the same moments.
STOPPING = 'Varic is stopping the setup run for this project.'
NOT_RUNNING = 'Nothing is running for this project, so there was nothing to stop.'
#: A conversation nobody spoke to for 30 minutes (`orchestrator.setup_inbox.PAUSED`).
PAUSED = 'Paused. Send a message to continue.'
ROW_GONE = 'Varic lost track of this run. Nothing was recorded for it.'
#: Stop on a run whose box can no longer hear it (`host_work.holder_gone`).
BOX_LOST = (
    'The worker running setup went away (reinstalled or offline). Nothing was saved — Set up again.'
)


def sse(obj: dict) -> str:
    return f'data: {json.dumps(obj)}\n\n'


def active_unit(project):
    return HostWork.objects.filter(
        project=project, kind=HostWork.Kind.SETUP, state__in=ACTIVE
    ).first()


def stop(project) -> str:
    """The Stop button. A running unit's box hears it on its next post and the agent stops at
    the next command boundary; a unit no box has claimed yet simply ends here, and so does one
    whose box can no longer hear it -- a cancel only a live agent reads would wait out the
    lease (real box reinstalled mid-run, 2026-10-03)."""
    work = active_unit(project)
    if work is None:
        return NOT_RUNNING
    if HostWork.objects.filter(pk=work.pk, state=State.QUEUED).exists():
        host_work.finish(work, state=State.FAILED, reason=setup_store.STOPPED, error_kind='stopped')
        setup_store.release(project, state=RunState.STOPPED, reason=setup_store.STOPPED)
        return STOPPING
    with transaction.atomic():
        work = _locked_running(work)
        if work is None:
            return STOPPING
        if _end_if_lost(project, work):
            return BOX_LOST
        HostWork.objects.filter(pk=work.pk).update(cancel_requested=True)
    return STOPPING


def _locked_running(work: HostWork) -> HostWork | None:
    host_work.lock_workspace_claims(work.workspace_id)
    return HostWork.objects.select_for_update().filter(pk=work.pk, state=State.RUNNING).first()


def _end_if_lost(project, work: HostWork) -> bool:
    if not host_work.holder_gone(work):
        return False
    host_work.finish(work, state=State.FAILED, reason=BOX_LOST, error_kind='box_lost')
    setup_store.release(project, state=RunState.FAILED, reason=BOX_LOST)
    setup_store.note_end(project, BOX_LOST)
    return True


def reap_stopping(project) -> None:
    """A Stop the box never read, ended once the box is gone. Stop pressed while the box was
    still posting only asks; a box that dies before its next post would leave the run
    "stopping" for the whole lease (live e2e, 2026-10-03). Called on the page's status poll;
    `holder_gone` asks the channel only after the unit has been quiet for `QUIET_S`."""
    work = (
        HostWork.objects.select_related('host')
        .filter(
            project=project, kind=HostWork.Kind.SETUP, state=State.RUNNING, cancel_requested=True
        )
        .first()
    )
    if work is None or not host_work.holder_gone(work):
        return
    with transaction.atomic():
        work = _locked_running(work)
        if work is not None:
            _end_if_lost(project, work)


def unit_asks(work: HostWork, frame: dict | None = None) -> list:
    """Every question the unit raised and nobody answered: its live `needs_you` frames plus the
    ones its terminal frame carries, one per command. The run ends; the question must not."""
    out, seen = [], set()
    raised = [f.get('ask') for f in work.frames or [] if f.get('event') == 'needs_you']
    for ask in [*raised, *((frame or {}).get('asks') or [])]:
        if isinstance(ask, dict) and ask.get('name') and ask['name'] not in seen:
            seen.add(ask['name'])
            out.append(ask)
    return out


def _row_frame(row) -> dict:
    """A terminal frame rebuilt from the project row, for a box whose agent predates the
    `frame` it now posts with its result."""
    if row is None:
        return {'kind': 'error', 'detail': ROW_GONE, 'blocked': False}
    if row.run_state != RunState.DONE:
        return {
            'kind': 'error',
            'detail': row.run_reason or ROW_GONE,
            'blocked': bool(row.run_blocked),
        }
    plan = row.plan or {}
    commands = [c for c in (plan.get('commands') or []) if isinstance(c, dict)]
    detail = row.run_detail or {}
    verified = row.verified_status == ProjectSetupRecipe.VerifiedStatus.OK
    return {
        'kind': 'done',
        'verified': verified,
        'partial': not verified,
        'why_partial': str(detail.get('why_partial') or ''),
        'weak_check': str(detail.get('weak_check') or ''),
        'blocked_by': str(detail.get('blocked_by') or ''),
        'runbook': row.runbook or '',
        'app_url': plan.get('app_url') or '',
        'end_check': plan.get('end_check') or [],
        'invented': list(detail.get('invented') or []),
        'recipe': None,
        'commands': commands,
        'plan': [],
        'report': {
            'verified': verified,
            'end_passed': verified,
            'end_details': [],
            'steps': steps(commands),
        },
        'asks': list(detail.get('asks') or []),
        'rejected': [],
        'why_not_recorded': '',
        'stored': True,
        'runtimes': dict(plan.get('runtimes') or {}),
    }


def terminal_frame(work: HostWork) -> dict:
    """How the unit ended, as the one frame that ends the stream.

    The box's own frame when it sent one -- the laptop's `done_frame` for the same outcome --
    with `stored` from what the result handler actually wrote: the worker records through
    `setup_store.record`, so a Save offered on top of it would be a second write.
    """
    if work.error_kind == 'paused':
        # The laptop's paused ending: the outcome's frame when it had one, and nothing it
        # verified is lost -- a checkpoint recorded that as it happened.
        frame = (work.result or {}).get('frame') or {'kind': 'done'}
        return {**frame, 'paused': True, 'detail': PAUSED, 'stored': False}
    if work.error_kind in ('stopped', 'box_lost'):
        return {
            'kind': 'done',
            'stopped': True,
            'detail': work.reason or setup_store.STOPPED,
            'asks': unit_asks(work),
        }
    frame = (work.result or {}).get('frame')
    if frame:
        out = {**frame, 'stored': work.state == State.DONE, 'asks': unit_asks(work, frame)}
        if work.error_kind == 'refused':
            out['why_not_recorded'] = work.reason
        return out
    if work.state == State.DONE or (work.result or {}).get('blocked'):
        return _row_frame(ProjectSetupRecipe.objects.filter(project_id=work.project_id).first())
    return {
        'kind': 'error',
        'detail': work.reason or setup_store.RUN_STOPPED,
        'blocked': False,
    }


def watch(work_id: int, since: int = 0, deadline: float | None = None):
    """Frames off one unit from `since`, then its terminal frame -- or, at the bound, a
    `follow` frame naming where to pick up."""
    deadline = deadline if deadline is not None else time.monotonic() + WATCH_S
    beat = time.monotonic() + BEAT_S
    seen_at = None
    yield sse({'kind': 'event', 'event': 'still_working'})
    while True:
        work = HostWork.objects.filter(pk=work_id).first()
        if work is None:
            yield sse({'kind': 'error', 'detail': ROW_GONE, 'blocked': False})
            return
        live = work.live_status or {}
        if live.get('at') != seen_at and work.state in ACTIVE:
            # The status line's source on a tab that streams and never polls (R733).
            seen_at = live.get('at')
            yield sse({'kind': 'event', 'event': 'live_status', 'status': live})
        for f in work.frames or []:
            i = f.get('i', -1)
            if i >= since:
                since = i + 1
                beat = time.monotonic() + BEAT_S
                yield sse({'kind': 'event', **{k: v for k, v in f.items() if k != 'i'}})
        if work.state not in ACTIVE:
            yield sse(terminal_frame(work))
            return
        now = time.monotonic()
        if now >= deadline:
            body = {'follow': True, 'work_id': work_id, 'since': since}
            yield sse({'kind': 'event', 'event': 'follow', 'body': body})
            return
        if now >= beat:
            beat = now + BEAT_S
            yield sse({'kind': 'event', 'event': 'still_working'})
        time.sleep(POLL_S)
