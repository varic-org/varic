"""What each KIND of box work does when it ends: a result arrives, or its box vanishes.

A plain module, for `host_work.py`'s reason: the sweeper is a celery task and must not need
ninja to run, so `on_lost` never touches a schema and `on_result` imports its one lazily.

An unknown kind is an explicit failure, never a quiet default: a kind nobody wrote a handler
for must not be "finished" by a handler written for something else.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import NamedTuple

from . import box_move, host_work
from .models import HostWork

State = HostWork.State

log = logging.getLogger('varic.devtools')

#: The runner process died without saying why -- the sentence the unit carries.
RUNNER_EXITED = 'The work on your worker stopped before it was finished.'

BOX_LOST = 'The worker running this stopped answering.'


class Handler(NamedTuple):
    on_result: Callable
    on_lost: Callable


def _out(**kw):
    from .schemas import WorkResultOut

    return WorkResultOut(**kw)


def _lost(work: HostWork) -> None:
    host_work.finish(work, state=State.FAILED, reason=host_work.HOST_LOST, error_kind='host_lost')


# -- setup -------------------------------------------------------------------------------


def _deleted(work: HostWork):
    """Deleted while it ran: the delete wins. Nothing is written for the project."""
    host_work.finish(
        work, state=State.FAILED, reason=box_move.PROJECT_DELETED, error_kind='deleted'
    )
    return _out(stored=False, state=State.FAILED, reason=box_move.PROJECT_DELETED)


def _setup_result(work: HostWork, payload):
    """Writes the PROJECT row through the same three refusals a person's Record press goes
    through (`setup_store.record`) -- the unattended path is exactly the one where a laxer
    near-copy would never be noticed."""
    from django.utils import timezone

    from . import issue_key_rule, setup_follow, setup_store
    from .models import ProjectSetupRecipe

    project = work.project
    if setup_store.deleted(project):
        return _deleted(work)
    issue_key_rule.note_found(project, payload.naming_rule)
    failed = ProjectSetupRecipe.RunState.FAILED
    # What the run asked and what the person had told it, kept on the row so the question is
    # still there to answer after a reload, and the yes re-runs with the same instructions.
    detail = {
        **dict(payload.detail or {}),
        'asks': setup_follow.unit_asks(work, payload.frame),
        'note': str((work.params or {}).get('note') or ''),
    }

    if payload.error_kind == 'stopped':
        # A person pressed Stop and nothing was proved. Its own state, as on a laptop: a
        # decision is not a failure and the page must not paint it as one.
        setup_store.release(
            project,
            state=ProjectSetupRecipe.RunState.STOPPED,
            reason=setup_store.STOPPED,
            detail=detail,
        )
        host_work.finish(work, state=State.FAILED, reason=setup_store.STOPPED, error_kind='stopped')
        return _out(stored=False, state=State.FAILED, reason=setup_store.STOPPED)

    if payload.error_kind == 'paused':
        # Nobody spoke to the conversation for 30 minutes and it had nothing verified to keep:
        # its own state, and the next message resumes it from the transcript and digest.
        paused = ProjectSetupRecipe.RunState.PAUSED
        setup_store.release(project, state=paused, reason='', detail=detail)
        host_work.finish(
            work, state=State.DONE, reason='', error_kind='paused', result={'frame': payload.frame}
        )
        return _out(stored=False, state=State.DONE)

    if not payload.ok:
        reason = payload.error or setup_store.RUN_STOPPED
        if payload.error_kind == 'clone_failed':
            reason = host_work.clone_failed(work, payload.error)
        setup_store.release(
            project, state=failed, reason=reason, blocked=payload.blocked, detail=detail
        )
        host_work.finish(
            work,
            state=State.FAILED,
            reason=reason,
            error_kind=payload.error_kind or ('blocked' if payload.blocked else ''),
            result={'blocked': payload.blocked, 'frame': payload.frame},
        )
        return _out(stored=False, state=State.FAILED, reason=reason)

    try:
        setup_store.record(
            project,
            runbook=payload.runbook,
            plan=payload.plan or {},
            verified=payload.verified,
            partial=payload.partial,
            machine=payload.machine or {'where': 'cage'},
            commit=payload.commit,
        )
    except setup_store.SetupRefused as exc:
        if setup_store.deleted(project):
            return _deleted(work)
        # R370 and its siblings. The previous recording is left exactly as it was: a run
        # that did not work must not erase the one that did.
        setup_store.release(project, state=failed, reason=str(exc), detail=detail)
        host_work.finish(
            work,
            state=State.FAILED,
            reason=str(exc),
            error_kind='refused',
            result={'frame': payload.frame},
        )
        return _out(stored=False, state=State.FAILED, reason=str(exc))

    setup_store.release(project, state=ProjectSetupRecipe.RunState.DONE, reason='', detail=detail)
    host_work.finish(
        work,
        state=State.DONE,
        reason='',
        result={
            'verified': payload.verified,
            'at': timezone.now().isoformat(),
            'frame': payload.frame,
        },
    )
    return _out(stored=True, state=State.DONE)


def _setup_lost(work: HostWork) -> None:
    from . import setup_store
    from .models import ProjectSetupRecipe

    if work.cancel_requested:
        # The person pressed Stop and the box went quiet before saying it had: the run they
        # ended has ended. Painting it "the box stopped answering" blames a box for a decision.
        host_work.finish(work, state=State.FAILED, reason=setup_store.STOPPED, error_kind='stopped')
        setup_store.release(
            work.project, state=ProjectSetupRecipe.RunState.STOPPED, reason=setup_store.STOPPED
        )
        return
    _lost(work)
    setup_store.release(
        work.project, state=ProjectSetupRecipe.RunState.FAILED, reason=host_work.HOST_LOST
    )


# -- process units: a runner the box supervises (tickets, rulebook scans) ----------------
# The work's own truth lives on its own rows (RunJob/ticket, ProjectRulebook), written by the
# runner over `/runner/*`. What the unit decides is only what happens to that work when the
# process under it goes away.


def _release(work: HostWork, reason: str, *, memory_limit: str | None = None) -> None:
    """`memory_limit` set (even '') = the runner was killed for memory: its tickets block."""
    if work.kind == HostWork.Kind.TICKETS:
        from .tasks.runs import release_project_jobs

        release_project_jobs(work.project, reason, memory_limit=memory_limit)
        return
    # Scans keep their own 5-attempt ladder: expire the lease and `reclaim_stale_scans`
    # re-queues or fails it exactly as it would for a fleet runner.
    from django.utils import timezone

    from .models import ProjectRulebook

    ProjectRulebook.objects.filter(project=work.project, scan_state='scanning').update(
        scan_lease_expires_at=timezone.now()
    )


def _process_result(work: HostWork, payload):
    """Idle or clean: DONE. A non-zero exit, a signal or a cancel: FAILED, and whatever the
    runner was holding is released rather than left RUNNING until its own lease runs out."""
    exit_info = {'idle': payload.idle, 'exit_code': payload.exit_code, 'signal': payload.signal}
    abnormal = (
        not payload.ok
        or payload.exit_code not in (None, 0)
        or bool(payload.signal)
        or payload.error_kind == 'cancelled'
    )
    if not abnormal:
        host_work.finish(work, state=State.DONE, reason='', result=exit_info)
        return _out(stored=True, state=State.DONE)
    reason = payload.error or RUNNER_EXITED
    kind = payload.error_kind or 'exited'
    log.log(
        logging.INFO if kind == 'cancelled' else logging.WARNING,
        'work %s (%s, project %s) ended: %s, exit %s, signal %s',
        work.id,
        work.kind,
        work.project_id,
        kind,
        payload.exit_code,
        payload.signal or '-',
    )
    host_work.finish(work, state=State.FAILED, reason=reason, error_kind=kind, result=exit_info)
    oom = str((payload.detail or {}).get('memory_limit') or '') if kind == 'oom' else None
    _release(work, reason, memory_limit=oom)
    return _out(stored=False, state=State.FAILED, reason=reason)


def _process_lost(work: HostWork) -> None:
    log.warning(
        'work %s (%s, project %s) lost: its box stopped answering',
        work.id,
        work.kind,
        work.project_id,
    )
    host_work.finish(work, state=State.FAILED, reason=BOX_LOST, error_kind='host_lost')
    _release(work, BOX_LOST)


def _agents_result(work: HostWork, payload):
    from . import agents_box

    return agents_box.on_result(work, payload)


def _agents_lost(work: HostWork) -> None:
    from . import agents_box

    agents_box.on_lost(work)


def _check_result(work: HostWork, payload):
    from . import agents_jobs

    agents_jobs.on_check(work, payload.ok, (payload.detail or {}).get('output'), payload.error)
    return _out(stored=True, state=State.DONE if payload.ok else State.FAILED)


def _check_lost(work: HostWork) -> None:
    from . import agents_jobs

    agents_jobs.on_check(work, False, None, BOX_LOST)


_HANDLERS = {
    HostWork.Kind.AGENTS: Handler(on_result=_agents_result, on_lost=_agents_lost),
    HostWork.Kind.CHECK: Handler(on_result=_check_result, on_lost=_check_lost),
    HostWork.Kind.SETUP: Handler(on_result=_setup_result, on_lost=_setup_lost),
    HostWork.Kind.TICKETS: Handler(on_result=_process_result, on_lost=_process_lost),
    HostWork.Kind.RULEBOOK_SCAN: Handler(on_result=_process_result, on_lost=_process_lost),
    HostWork.Kind.CLONE: Handler(
        on_result=box_move.on_clone_result, on_lost=box_move.on_clone_lost
    ),
    HostWork.Kind.PURGE: Handler(
        on_result=box_move.on_purge_result, on_lost=box_move.on_purge_lost
    ),
}


def handler(kind: str) -> Handler:
    try:
        return _HANDLERS[kind]
    except KeyError:
        raise ValueError(f'No handler for box work of kind {kind!r}.') from None
