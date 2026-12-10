"""Move a project from one box to another: copy, switch, clean up.

1. `start` queues a `clone` unit pinned to the NEW box. The project stays where it is.
2. The new box answers with the commit it now holds (`on_clone_result`). Only then does
   `Project.box` change -- inside the claim lock, with the project's queued units locked, so
   no box can claim one of them halfway through. Queued units follow `project.box` at claim
   time, so switching the project is what moves them; work already running keeps its lease
   on the old box and reports there (`host_work.held_by`).
3. A `purge` unit pinned to the OLD box removes its copy.

A clone that fails leaves the project on the old box, with the reason on the clone unit.
Moving back is the same flow; there is no undo. A move no box has started is superseded by the
next one and can be taken back (`cancel`), so a move queued on a box that never comes back
cannot pin the project.

**A deleted project leaves every box** (`purge_everywhere`): a purge is queued on each box that
holds a copy, and a copy that lands after the delete is purged where it landed.

**A box that serves a project holds its code** (`ensure_code`). The guarantee is the SERVER'S,
not a box-side fallback that clones on a read that misses: a copy is a unit with a lease, a
reason and a result, which a read inside an 8-second RPC deadline can be none of. Every way
a project gains a box queues the copy -- the first box, a default-box assignment, cutover --
and so does the box itself saying it has no copy (its channel hello, `boxlink/app.py`), which
is what heals a server rebuilt under an existing box. That copy is a clone pinned to the box
the project is ALREADY on; it is not a move and `status` does not report it as one.

A plain module, `host_work.py`'s reason: the result handlers run from the box's H5 post and
the sweeper, neither of which should need ninja.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from . import box_code, branch_truth, host_work
from .models import HostWork, Project, WorkerHost

Kind = HostWork.Kind
State = HostWork.State
ACTIVE = (State.QUEUED, State.RUNNING)

CLONE_FAILED = "The new worker could not copy this project's code, so it stayed where it was."
CLONE_LOST = 'The new worker stopped answering while copying the code, so the project stayed put.'
PURGE_FAILED = "The old worker could not remove its copy of this project's code."
PURGE_LOST = 'The old worker stopped answering while removing its copy of the code.'
TARGET_GONE = 'The new worker was removed or moved to another workspace, so the project stayed put.'
COPYING_NOW = '{box} is copying the code right now. It takes a minute; move again after that.'
CANCELLED = 'The move was cancelled, so the project stayed where it was.'
NOTHING_TO_CANCEL = 'This project is not moving.'
PROJECT_DELETED = 'The project was deleted, so its code is being removed from this worker.'


def _out(**kw):
    from .schemas import WorkResultOut

    return WorkResultOut(**kw)


class MoveRefused(Exception):
    """A move that cannot start, said in a sentence."""


def start(project, target) -> HostWork:
    """Queue the copy onto `target`. The caller has proved `target` is in the project's
    workspace; this refuses the two moves that make no sense."""
    if project.box_id == target.id:
        raise MoveRefused('This project is already on that worker.')
    if target.this_computer:
        raise MoveRefused(
            '"This computer" only holds projects that were created from a folder on it.'
        )
    if project.box_id is not None and project.box.this_computer:
        raise MoveRefused(
            'This project reads its code from a folder on this computer, so there is '
            'nothing to move to a worker.'
        )
    if not target.enabled:
        raise MoveRefused('That worker is switched off, so it cannot take this project.')
    if project.box_id is None:
        # Nothing to move off, so nothing to wait for: it is on `target` now, copy pending.
        from . import boxes

        boxes.set_project_box(project, target)
        return HostWork.objects.filter(project=project, kind=Kind.CLONE).order_by('-id').first()
    with transaction.atomic():
        box_id = (
            Project.objects.select_for_update()
            .filter(pk=project.pk)
            .values_list('box_id', flat=True)
        ).first()
        # A copy still waiting for the box the project is leaving is not worth keeping, and
        # neither is a move no box has started: the newer choice supersedes it. A move queued
        # on an offline box used to 409 every later move until the box was removed (real
        # box, 2026-09-27).
        HostWork.objects.filter(project=project, kind=Kind.CLONE, state=State.QUEUED).delete()
        active = HostWork.objects.filter(project=project, kind=Kind.CLONE, state__in=ACTIVE).first()
        if active is not None and active.pinned_to_id == box_id:
            raise MoveRefused('This worker is still copying the code. Try again in a minute.')
        if active is not None:
            raise MoveRefused(COPYING_NOW.format(box=_name(active)))
        return host_work.enqueue(
            project, kind=Kind.CLONE, ref=branch_truth.known(project), pinned_to=target
        )


def _name(work: HostWork) -> str:
    return work.pinned_to.name if work.pinned_to_id else 'The new worker'


def cancel(project) -> None:
    """Take back a move that has not landed. A copy no box has started is deleted. One a box
    is running ends now only when that box is offline -- its lease would otherwise hold the
    project for ten minutes -- because an online box finishes in moments and its result is
    the move the person asked for."""
    with transaction.atomic():
        clone = (
            HostWork.objects.select_for_update(of=('self',))
            .select_related('pinned_to')
            .filter(project=project, kind=Kind.CLONE, state__in=ACTIVE)
            .exclude(pinned_to_id=project.box_id)
            .first()
        )
        if clone is None:
            raise MoveRefused(NOTHING_TO_CANCEL)
        if clone.state == State.QUEUED:
            clone.delete()
            return
        if box_code.online(clone.pinned_to):
            raise MoveRefused(COPYING_NOW.format(box=_name(clone)))
        host_work.finish(clone, state=State.FAILED, reason=CANCELLED, error_kind='cancelled')


def _has_code(project, box_id) -> bool:
    """Whether the server has seen `box_id` take this project's code and not give it back."""
    last = (
        HostWork.objects.filter(
            project=project, pinned_to_id=box_id, kind__in=(Kind.CLONE, Kind.PURGE)
        )
        .filter(Q(state=State.DONE) | Q(kind=Kind.CLONE, state__in=ACTIVE))
        .order_by('-id')
        .first()
    )
    return last is not None and last.kind == Kind.CLONE


def _may_hold_code(project, box_id) -> bool:
    """Whether ANY copy of the project's code may be on `box_id` since its last finished
    cleanup: a reference copy that landed or was cut off mid-way, or a setup, ticket or scan the
    box ran (setup's mirror, the runner's clone). A copy that failed cleans up after itself, so
    it leaves nothing to purge -- a purge for it waited forever on boxes that never came back
    (real box, 2026-09-27)."""
    units = HostWork.objects.filter(project=project)
    purged = (
        units.filter(pinned_to_id=box_id, kind=Kind.PURGE, state=State.DONE)
        .order_by('-id')
        .values_list('id', flat=True)
        .first()
    )
    copies = Q(kind=Kind.CLONE, pinned_to_id=box_id) & (
        Q(state__in=(State.RUNNING, State.DONE)) | Q(error_kind='host_lost')
    )
    ran = Q(host_id=box_id) & ~Q(kind__in=(Kind.CLONE, Kind.PURGE)) & ~Q(state=State.QUEUED)
    return units.filter(id__gt=purged or 0).filter(copies | ran).exists()


def copy_failed(project) -> HostWork | None:
    """The latest copy onto the box the project is on, when it failed and nothing replaced it."""
    last = (
        HostWork.objects.filter(project=project, kind=Kind.CLONE, pinned_to_id=project.box_id)
        .order_by('-id')
        .first()
    )
    return last if last is not None and last.state == State.FAILED else None


def retry_copy(project) -> HostWork | None:
    """A person changed what the copy depends on (a credential, the repo): try a failed one
    again rather than leave the box step red until something else happens to queue it."""
    return ensure_code(project) if copy_failed(project) is not None else None


def ensure_code(project, *, missing: bool = False) -> HostWork | None:
    """Queue a copy of the project's code onto the box it is on, unless that box has it.

    `missing` is the box's own word that its copy is gone, which beats the server's history.
    A project with no repo has nothing to copy; one already moving gets its code from the move.
    """
    project.refresh_from_db(fields=['box', 'github_repo', 'default_branch', 'deleted_at'])
    # A copy for a deleted project would cancel the purge that removes it (`enqueue`).
    if project.box_id is None or not project.github_repo or project.deleted_at is not None:
        return None
    if project.box.this_computer:
        # Its code is the folder it was created from; there is no copy to make.
        return None
    if HostWork.objects.filter(project=project, kind=Kind.CLONE, state__in=ACTIVE).exists():
        return None
    if not missing and _has_code(project, project.box_id):
        return None
    return host_work.enqueue(
        project, kind=Kind.CLONE, ref=branch_truth.known(project), pinned_to=project.box
    )


def purge_everywhere(project) -> list:
    """The project was deleted: nothing it queued is worth running, and every box that holds a
    copy of its code -- the reference clone, setup's mirror, the runner's clone -- removes it.
    Returns the purge units. An offline box removes its copy when it reconnects, provided it
    does so before the delete's grace period hard-deletes the row (and its units).

    Never "This computer": what that box holds is the folder the project was created from,
    which is the person's own and outlives the project (`host_work.enqueue` refuses it too)."""
    HostWork.objects.filter(project=project, state=State.QUEUED).exclude(kind=Kind.PURGE).delete()
    boxes = WorkerHost.objects.filter(
        workspace_id=project.workspace_id, this_computer=False
    ).order_by('id')
    return [
        host_work.enqueue(project, kind=Kind.PURGE, pinned_to=box)
        for box in boxes
        if _may_hold_code(project, box.id) or _purging(project, box.id)
    ]


def _purging(project, box_id) -> bool:
    return HostWork.objects.filter(
        project=project, pinned_to_id=box_id, kind=Kind.PURGE, state__in=ACTIVE
    ).exists()


def heal(box_id: int, project_ids) -> list:
    """The box says it holds no copy of these projects: queue one for each it really serves.
    Returns the ids a copy was queued for."""
    projects = Project.objects.filter(pk__in=project_ids, box_id=box_id, deleted_at__isnull=True)
    return [p.id for p in projects if ensure_code(p, missing=True) is not None]


def _switch(work: HostWork) -> Project | None:
    """Point the project at the box that now holds its code, and queue the old box's cleanup.
    None when the new box is no longer one this project can use."""
    with transaction.atomic():
        host_work.lock_workspace_claims(work.workspace_id)
        project = (
            Project.objects.select_for_update(of=('self',))
            .select_related('box')
            .get(pk=work.project_id)
        )
        target = work.host
        if target is None or target.workspace_id != project.workspace_id:
            return None
        list(
            HostWork.objects.select_for_update().filter(
                project=project, state=State.QUEUED, pinned_to__isnull=True
            )
        )
        old = project.box
        Project.objects.filter(pk=project.pk).update(box=target)
        # A unit that said "no box is connected" was talking about the old box.
        HostWork.objects.filter(
            project=project, state=State.QUEUED, pinned_to__isnull=True, error_kind='no_host'
        ).update(error_kind='', reason='')
        if old is not None and old.id != target.id and _may_hold_code(project, old.id):
            host_work.enqueue(project, kind=Kind.PURGE, pinned_to=old)
        return project


def on_clone_result(work: HostWork, payload):
    head = str((payload.detail or {}).get('head') or '')
    if Project.objects.filter(pk=work.project_id, deleted_at__isnull=False).exists():
        # Deleted while the copy ran: the copy goes too, from the box it landed on.
        host_work.finish(work, state=State.FAILED, reason=PROJECT_DELETED, error_kind='deleted')
        if work.host_id and payload.ok:
            host_work.enqueue(work.project, kind=Kind.PURGE, pinned_to=work.host)
        return _out(stored=False, state=State.FAILED, reason=PROJECT_DELETED)
    if not payload.ok or not head:
        reason = payload.error or CLONE_FAILED
        if payload.error_kind == 'clone_failed':
            reason = host_work.clone_failed(work, payload.error)
        host_work.finish(
            work,
            state=State.FAILED,
            reason=reason,
            error_kind=payload.error_kind or 'clone_failed',
        )
        return _out(stored=False, state=State.FAILED, reason=reason)
    if _switch(work) is None:
        host_work.finish(work, state=State.FAILED, reason=TARGET_GONE, error_kind='box_removed')
        return _out(stored=False, state=State.FAILED, reason=TARGET_GONE)
    host_work.finish(work, state=State.DONE, reason='', result={'head': head})
    return _out(stored=True, state=State.DONE)


def on_clone_lost(work: HostWork) -> None:
    host_work.finish(work, state=State.FAILED, reason=CLONE_LOST, error_kind='host_lost')


def on_purge_result(work: HostWork, payload):
    if payload.ok:
        host_work.finish(work, state=State.DONE, reason='')
        return _out(stored=True, state=State.DONE)
    reason = payload.error or PURGE_FAILED
    host_work.finish(
        work, state=State.FAILED, reason=reason, error_kind=payload.error_kind or 'purge_failed'
    )
    return _out(stored=False, state=State.FAILED, reason=reason)


def on_purge_lost(work: HostWork) -> None:
    host_work.finish(work, state=State.FAILED, reason=PURGE_LOST, error_kind='host_lost')


def _cleanup(project, purge) -> dict | None:
    """The old box's cleanup, as a NOTE beside a finished move -- never a step it waits on. An
    offline old box removes its copy when it reconnects; until then the move is done."""
    if purge is None or purge.state == State.DONE:
        return None
    box = purge.pinned_to
    name = box.name if box is not None else 'The old worker'
    online = box_code.online(box)
    if purge.state == State.FAILED:
        note = purge.reason or PURGE_FAILED
    elif purge.state == State.RUNNING:
        note = f'Removing the copy of the code from {name}.'
    elif online:
        note = f'{name} removes its copy of the code in a moment.'
    else:
        note = host_work.box_offline(Kind.PURGE, name)
    return {
        'box_id': purge.pinned_to_id,
        'box_name': name,
        'state': purge.state,
        'online': online,
        'note': note,
    }


def status(project) -> dict:
    """Where the latest move is: `cloning`, `failed` or `idle`.

    A move is DONE the moment the project switches: chat and queued work already run on the
    new box. The old box's cleanup rides beside it as `cleanup` (a note, never a spinner) --
    an offline old box used to hold Settings at "Cleaning up" forever (real box, 2026-09-27).
    `failed` is only ever about the LATEST clone, so it stays on screen until the next move.
    """
    # A copy onto the box the project is already on is `ensure_code`, not a move -- unless it
    # is a move that has landed, which is the one that is DONE.
    clone = (
        HostWork.objects.filter(project=project, kind=Kind.CLONE)
        .exclude(~Q(state=State.DONE), pinned_to_id=project.box_id)
        .order_by('-id')
        .first()
    )
    if clone is None:
        return {'state': 'idle', 'target_box_id': None, 'reason': '', 'cleanup': None}
    if clone.state in ACTIVE:
        return {
            'state': 'cloning',
            'target_box_id': clone.pinned_to_id,
            'reason': clone.reason,
            'cleanup': None,
        }
    if clone.state == State.FAILED:
        return {
            'state': 'failed',
            'target_box_id': clone.pinned_to_id,
            'reason': clone.reason,
            'cleanup': None,
        }
    purge = (
        HostWork.objects.filter(project=project, kind=Kind.PURGE, id__gt=clone.id)
        .select_related('pinned_to')
        .order_by('-id')
        .first()
    )
    return {
        'state': 'idle',
        'target_box_id': clone.pinned_to_id,
        'reason': '',
        'cleanup': _cleanup(project, purge),
    }
