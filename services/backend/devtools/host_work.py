"""One address for a unit of box work: enqueue it, claim it, extend it, end it, sweep it.

A plain module rather than an `api.<helper>`, for `setup_store.py`'s reason and one more of
its own: the SWEEPER is a celery task and must not need ninja to run, and the route module
and the task must refuse the identical things. Two copies of "is this box allowed to have
this" is one copy and one near-copy, and the near-copy is always the one nobody reads.

**The claim is a conditional UPDATE inside an advisory lock, never a read-then-write.** The
lock serialises the cap check against the claim, because two boxes polling in the same
instant can both read "0 in flight < 1" and both start. The state transition is what
actually claims, so even without the lock there is one winner -- the lock is what keeps the
COUNT honest.

**The lease is READ, not just written.** A box SIGKILLed, OOMed or unplugged never reaches
its result post. `reclaim_stale_work` fails those rows by name (`host_lost`); nothing waits
for a box that is not coming back. This repository has shipped the spinner-forever failure
twice and both times the missing piece was a lease nobody consulted.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.dblock import xact_lock
from setup_core import transcript

from . import host_work_gate, local_box
from .execution import PROJECTLESS
from .host_work_words import (  # noqa: F401 -- re-exported: call sites name `host_work`
    BOX_REMOVED,
    HOST_LOST,
    NO_CREDENTIAL,
    NO_HOST,
    box_gone,
    box_offline,
    clone_failed,
)
from .models import HostWork, Project, WorkerHost, WorkerHostProject, Workspace

State = HostWork.State

#: Its own namespace, so a setup claim never serialises against a coding claim.
#: 1_000_001 run claim · 2_000_001 capacity · 3_000_001 scan (a test asserts the
#: disjointness).
#: 6_000_001 seeds skills (`agentbuilder.default_skills`) · 7_000_001 an agent's source call
#: (`agents_sources_call`).
HOST_CLAIM_LOCK_KEY = 5_000_001

#: How long a claim stays believable without the box saying anything. H4 extends it on every
#: post and the floor is one post per 10s, so this is generous by two orders of magnitude --
#: it is a dead-box detector, not a progress timer.
LEASE_S = 10 * 60

#: How many frames the row keeps. A bounded TAIL: the full log rides the result. Unbounded,
#: one chatty run turns a JSON column into the reason the status endpoint is slow.
FRAME_TAIL = 200

#: How stale `last_seen_at` may be before a box counts as gone. It has to be read against
#: the COARSENING, not against the poll interval: `WorkerHostAuth` only writes the column
#: when it is already 5 minutes old, so anything under ten minutes calls a healthy box dead.
HOST_LIVE_S = 15 * 60

#: Below this the box refuses to claim and says why, so the surface can say "the box is out
#: of disk" instead of a build dying halfway through an install. Only applied to a box that
#: has actually reported: 0 means "never observed", not "no disk left".
MIN_FREE_GB = 10

#: Units every box serves whatever its `work_kinds` say, and which need no model key: moving a
#: project onto or off a box is not a job an operator opts a box into.
HOUSEKEEPING = frozenset({HostWork.Kind.CLONE, HostWork.Kind.PURGE})


def no_host(project) -> str:
    return local_box.AGENT_DOWN if local_box.runs_here(project) else NO_HOST


def lock_workspace_claims(workspace_id) -> None:
    """Serialise against every box claim in this workspace until the transaction ends."""
    xact_lock(HOST_CLAIM_LOCK_KEY, workspace_id)


# -- the queue -------------------------------------------------------------------------


def enqueue(
    project,
    *,
    kind: str = HostWork.Kind.SETUP,
    ref: str = '',
    image: str = '',
    attempt: int = 1,
    pinned_to=None,
    params: dict | None = None,
):
    """Put one unit on the queue for the project's box, or return the one already active.

    The box is `project.box`, read at claim time: a project moved to another box before its
    unit is claimed goes with it. `one_active_unit_per_project_kind` is what makes a racing
    second enqueue land on the first unit instead of beside it. A project with no box of its
    own is given the workspace's default, so the unit has somewhere to go.
    """
    if pinned_to is not None and pinned_to.this_computer:
        # A pinned unit is a copy or a removal of a project's code on that box. On this
        # computer the code is the person's own folder: nothing is ever aimed at it.
        raise ValueError('no unit is ever pinned to "This computer"')
    # A pinned unit goes to its box; giving the project a box here would queue a copy for a
    # project that may be on its way out (`box_move.purge_everywhere`).
    if project.box_id is None and project.workspace_id is not None and pinned_to is None:
        default_id = (
            Workspace.objects.filter(pk=project.workspace_id)
            .values_list('default_box_id', flat=True)
            .first()
        )
        if default_id is not None:
            from . import box_move

            Project.objects.filter(pk=project.pk).update(box_id=default_id)
            project.box_id = default_id
            box_move.ensure_code(project)
    if kind == HostWork.Kind.CLONE and pinned_to is not None:
        # A fresh copy supersedes a cleanup still waiting on the same box; left queued, the two
        # could run side by side and the purge delete the copy that just landed.
        HostWork.objects.filter(
            project=project, kind=HostWork.Kind.PURGE, pinned_to=pinned_to, state=State.QUEUED
        ).delete()
    try:
        with transaction.atomic():
            return HostWork.objects.create(
                project=project,
                workspace_id=project.workspace_id,
                kind=kind,
                ref=ref,
                image=image,
                attempt=attempt,
                pinned_to=pinned_to,
                params=dict(params or {}),
            )
    except IntegrityError:
        # A move unit is unique per box (`one_active_move_unit_per_project_box`), not per kind.
        per_box = {'pinned_to': pinned_to} if kind in HOUSEKEEPING else {}
        return HostWork.objects.get(
            project=project, kind=kind, state__in=[State.QUEUED, State.RUNNING], **per_box
        )


def enqueue_once(project, kind: str = HostWork.Kind.SETUP, params: dict | None = None):
    """The unit already queued or running for this project and kind, else a new one. A second
    early press must not queue a second run behind the first.

    `params` land on a unit still QUEUED -- the later press is what the person meant now -- and
    never on one a box already holds, which has read its own."""
    pending = HostWork.objects.filter(
        project=project, kind=kind, state__in=[State.QUEUED, State.RUNNING]
    ).first()
    if pending is None:
        return enqueue(project, kind=kind, params=params)
    if params is not None:
        HostWork.objects.filter(pk=pending.pk, state=State.QUEUED).update(params=dict(params))
    return pending


def queued_extras(project, kind: str) -> dict:
    """`queued` + `queued_reason` for a status answer, OMITTED when nothing is waiting."""
    work = HostWork.objects.filter(project=project, kind=kind, state=State.QUEUED).first()
    if work is None:
        return {}
    return {'queued': True, 'queued_reason': work.reason}


def _effective_kinds(host: WorkerHost, edge) -> list:
    if edge is not None and edge.work_kinds:
        return list(edge.work_kinds)
    return list(host.work_kinds or [])


def _excluded_ids(host: WorkerHost):
    return WorkerHostProject.objects.filter(host=host, allowed=False).values_list(
        'project_id', flat=True
    )


def live_host_exists(project, kind: str, host=None, workspace_id=None) -> bool:
    """Whether THIS PROJECT'S box (or the box a unit is pinned to) could pick this up. The
    liveness branch the original wedge lacked: 'nothing has happened' and 'nothing can happen'
    are different sentences. Another workspace's live box is not a reason to say "running".
    Work with no project names its box and its workspace (`execution`)."""
    host = host or getattr(project, 'box', None)
    tenant = project.workspace_id if project is not None else workspace_id
    if host is None or not host.enabled or host.workspace_id != tenant:
        return False
    if host.last_seen_at is None:
        return False
    live = local_box.AGENT_GONE_AFTER if host.this_computer else timedelta(seconds=HOST_LIVE_S)
    if host.last_seen_at <= timezone.now() - live:
        return False
    edge = WorkerHostProject.objects.filter(host=host, project=project).first() if project else None
    if edge is not None and not edge.allowed:
        return False
    return kind in HOUSEKEEPING or kind in _effective_kinds(host, edge)


def _housekeeping_running(work) -> bool:
    """A copy and a cleanup of one project on one box run one at a time, oldest first: side by
    side, the purge could delete the copy as it lands."""
    return HostWork.objects.filter(
        project_id=work.project_id,
        pinned_to_id=work.pinned_to_id,
        kind__in=HOUSEKEEPING,
        state=State.RUNNING,
    ).exists()


#: The phases a box reports for a setup conversation resting on the person.
RESTING = (transcript.WAITING, transcript.DONE)
#: Agent turns at once on one box, outside `max_concurrent`: one waiting on a person's approval
#: must not hold up setup, tickets or other agents (host_agent/agent_unit.SLOTS).
AGENT_SLOTS = 4
#: Kinds that take no `max_concurrent` slot. A rulebook scan is one read-only model turn: it
#: runs beside setup, one at a time on a box.
UNSLOTTED = (HostWork.Kind.AGENTS, HostWork.Kind.CHECK, HostWork.Kind.RULEBOOK_SCAN)


def claim(host: WorkerHost, kinds, protocol: int = 1, caps=()):
    """The oldest queued unit this box may serve, moved to RUNNING. None means nothing to do.

    Everything that could let a box take more than it should -- the enabled check, the disk
    floor, the in-flight count -- happens INSIDE the advisory lock with the transition, so a
    second poller cannot read a stale count between the check and the write. With nothing
    queued, a protocol-2 box may be handed a ticket unit derived from its projects' own
    state (`host_demand`). Work with no project goes only to a box whose agent says it
    runs it (`caps`): an older agent reads the project of everything it claims.
    """
    mine = set(host.work_kinds or []) | (set() if host.this_computer else HOUSEKEEPING)
    if HostWork.Kind.AGENTS in mine:  # a box that runs agents runs their jobs' checks
        mine.add(HostWork.Kind.CHECK)
    wanted = {k for k in kinds if k in mine}
    if not host.enabled or not wanted or host.workspace_id is None:
        return None
    # Not on this computer: a laptop's agent keeps its own (lower) floor.
    if not host.this_computer and host.observed_at and host.disk_free_gb < MIN_FREE_GB:
        return None

    with transaction.atomic():
        # Per workspace: one tenant's boxes never wait on another's claim.
        lock_workspace_claims(host.workspace_id)

        # A setup conversation resting on the person (waiting for an answer, or done and open
        # for follow-ups) keeps its container on the box but not a slot: only working counts.
        running = HostWork.objects.filter(host=host, state=State.RUNNING)
        in_flight = (
            running.exclude(kind__in=UNSLOTTED)
            .exclude(kind=HostWork.Kind.SETUP, phase__in=RESTING)
            .count()
        )
        if in_flight >= host.max_concurrent:
            wanted &= set(UNSLOTTED)
        if running.filter(kind=HostWork.Kind.AGENTS).count() >= AGENT_SLOTS:
            wanted -= {HostWork.Kind.AGENTS}
        if running.filter(kind=HostWork.Kind.RULEBOOK_SCAN).exists():
            wanted -= {HostWork.Kind.RULEBOOK_SCAN}
        if not wanted:
            return None

        now = timezone.now()
        candidates = (
            HostWork.objects.filter(
                Q(pinned_to=host) | Q(pinned_to__isnull=True, project__box=host),
                state=State.QUEUED,
                kind__in=wanted,
                workspace_id=host.workspace_id,
            )
            .exclude(project_id__in=_excluded_ids(host))
            # A clone or purge whose box was deleted went nowhere; it must never fall through
            # to the project's CURRENT box, where a purge would delete the live copy.
            .exclude(kind__in=HOUSEKEEPING, pinned_to__isnull=True)
            .select_related('project')
            .order_by('id')
            # `of`: the project is the nullable side of an outer join, which Postgres refuses
            # to lock -- and the unit row is the only one this claim writes.
            .select_for_update(skip_locked=True, of=('self',))
        )
        if PROJECTLESS not in caps:
            candidates = candidates.exclude(project__isnull=True)
        for work in candidates:
            if work.kind in HOUSEKEEPING and _housekeeping_running(work):
                continue
            quick = work.kind in HOUSEKEEPING or work.kind == HostWork.Kind.CHECK
            missing = '' if quick else host_work_gate.credential_missing(work)
            if missing:
                # D3, and an early press never refuses: the unit STAYS QUEUED and says what
                # is missing, so adding the key is all it takes -- no second press.
                if work.error_kind != 'no_credential':
                    HostWork.objects.filter(pk=work.pk).update(
                        error_kind='no_credential', reason=missing, updated_at=now
                    )
                continue
            HostWork.objects.filter(pk=work.pk).update(
                state=State.RUNNING,
                host=host,
                claimed_at=now,
                lease_expires_at=now + timedelta(seconds=LEASE_S),
                error_kind='',
                reason='',
                updated_at=now,
            )
            work.refresh_from_db()
            if work.kind == HostWork.Kind.SETUP:
                # A press with no box queued WITHOUT the project's run slot, whose lease would
                # sweep a run still waiting for a box. It is taken here; a press made while a
                # box was live already holds it, so that one only extends the lease.
                from . import setup_store

                seed = {'transcript': list((work.params or {}).get('transcript') or [])}
                if not setup_store.claim(work.project, origin='manual', detail=seed):
                    setup_store.touch(work.project)
            if work.kind == HostWork.Kind.RULEBOOK_SCAN:
                from . import rulebook_scan

                rulebook_scan.claimed(work)
            return work
        from . import host_demand

        return host_demand.derive(host, wanted, protocol)


# -- the run ---------------------------------------------------------------------------


def held_by(work_id: int, host: WorkerHost):
    """The unit this box is allowed to write to, or None. A box that lost its lease and
    came back must not overwrite the answer that replaced it -- so the holder, the state and
    the lease are all part of "is this yours"."""
    if host.workspace_id is None:
        return None
    return HostWork.objects.filter(
        pk=work_id,
        host=host,
        workspace_id=host.workspace_id,
        state=State.RUNNING,
        lease_expires_at__gt=timezone.now(),
    ).first()


#: A held unit posts at least every 10s; this long without one, on a box whose channel is
#: down, is a box that is gone -- not one between posts.
QUIET_S = 60


def holder_gone(work: HostWork) -> bool:
    """Whether the box holding this RUNNING unit can no longer act on it, so a cancel would
    wait out the lease: the unit has gone quiet AND either the box re-enrolled since the claim
    (the reinstall restarted the agent that held it) or it is offline. A rotation alone is not
    enough -- the replaced-token agent may keep posting and finish the unit -- so a box still
    posting is live."""
    from . import box_code

    last_post = work.lease_expires_at - timedelta(seconds=LEASE_S)
    if last_post > timezone.now() - timedelta(seconds=QUIET_S):
        return False
    host = work.host
    if host.rotated_at is not None and work.claimed_at < host.rotated_at:
        return True
    return host.this_computer or not box_code.online(host)  # here: quiet is gone


def progress(
    work: HostWork, *, seq: int, frames, phase: str = '', status: dict | None = None
) -> HostWork:
    """Extend the lease, append the tail, DROP a replay. H4 is the only heartbeat.

    Two endpoints where one does the job is two contract surfaces and two ways to disagree
    about liveness, so there is no separate heartbeat: every progress post is the beat.
    """
    now = timezone.now()
    fields = {
        'lease_expires_at': now + timedelta(seconds=LEASE_S),
        'updated_at': now,
    }
    if phase:
        fields['phase'] = phase
    if status:
        from .setup_live import stamped

        fields['live_status'] = stamped(status)
    if seq > work.frame_seq:
        # Each frame is numbered as it lands (`i`), so a watcher following this unit can ask
        # for "everything after n" off a tail that drops its head.
        tail = list(work.frames or [])
        n = tail[-1].get('i', len(tail) - 1) + 1 if tail else 0
        for f in frames or []:
            if isinstance(f, dict):
                tail.append({**f, 'i': n})
                n += 1
        fields['frames'] = tail[-FRAME_TAIL:]
        fields['frame_seq'] = seq
    HostWork.objects.filter(pk=work.pk).update(**fields)
    if work.kind == HostWork.Kind.SETUP:
        # The PROJECT row's lease too: `setup_store._sweep` fails a `running` recipe whose
        # lease ran out, and a capture longer than it is a live run the page would give up on.
        from . import setup_store

        setup_store.touch(work.project)
    work.refresh_from_db()
    return work


def _end(work: HostWork, *, state: str, reason: str, error_kind: str = '', result=None) -> None:
    from . import llm_tokens

    llm_tokens.revoke(work)
    now = timezone.now()
    HostWork.objects.filter(pk=work.pk).update(
        state=state,
        ended_at=now,
        lease_expires_at=None,
        phase='',
        reason=reason,
        error_kind=error_kind,
        result=dict(result or {}),
        updated_at=now,
    )


def finish(work: HostWork, *, state: str, reason: str, error_kind: str = '', result=None) -> None:
    _end(work, state=state, reason=reason, error_kind=error_kind, result=result)


# -- the sweep -------------------------------------------------------------------------


def reclaim(now=None) -> dict:
    """Two clauses, and the difference between them is the whole point.

    A RUNNING unit whose lease expired is LOST, and its kind decides what that means
    (`host_work_kinds`): setup fails `host_lost` -- the workspace went with the box -- a
    ticket unit releases its tickets, each re-queued once before it stops by name, and a
    rulebook scan goes back on the queue. A
    QUEUED unit with no live box STAYS QUEUED and is merely NAMED -- flipping it to failed
    would throw away work nobody decided to abandon, and a box coming online tomorrow should
    still pick it up.
    """
    from . import host_work_kinds

    now = now or timezone.now()
    lost = named = cleared = 0

    for work in HostWork.objects.filter(
        state=State.RUNNING, lease_expires_at__lt=now
    ).select_related('project'):
        host_work_kinds.handler(work.kind).on_lost(work)
        lost += 1

    for work in HostWork.objects.filter(state=State.QUEUED).select_related(
        'project__box', 'pinned_to'
    ):
        box = work.pinned_to
        if work.kind in HOUSEKEEPING and box is None:
            _end(work, state=State.FAILED, reason=BOX_REMOVED, error_kind='box_removed')
            continue
        if work.kind in HOUSEKEEPING and (not box.enabled or box.workspace_id != work.workspace_id):
            # Never coming back for this project: waiting on it would hold the unit forever.
            reason = box_gone(work.kind, box.name)
            _end(work, state=State.FAILED, reason=reason, error_kind='box_removed')
            continue
        stranded = not live_host_exists(work.project, work.kind, box, work.workspace_id)
        if stranded and work.error_kind != 'no_host':
            reason = box_offline(work.kind, box.name) if box is not None else no_host(work.project)
            HostWork.objects.filter(pk=work.pk).update(error_kind='no_host', reason=reason)
            named += 1
        elif not stranded and work.error_kind == 'no_host':
            # A box came back. The row must stop saying otherwise, or the page keeps the
            # stale reason next to a queue that is now moving.
            HostWork.objects.filter(pk=work.pk).update(error_kind='', reason='')
            cleared += 1

    return {'host_lost': lost, 'no_host': named, 'cleared': cleared}
