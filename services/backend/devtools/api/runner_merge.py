"""The runner merge-op lifecycle.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.dblock import xact_lock

from .. import api, requester
from ..api import RunnerTokenAuth
from ..models import RunSession
from ..schemas import MergeOpOut, MergeOpResult
from . import delivery

router = api.router


@router.get('/runner/next-merge-op/', response={200: MergeOpOut, 204: None}, auth=RunnerTokenAuth())
def next_merge_op(request, caps: str | None = None):
    """Claim a pending Stream merge operation (sync or ship). Serialized via advisory lock.
    Ship is fully serialized project-wide (at most one ship leased at a time — the merge
    queue); syncs for different streams can run concurrently. Leased for 15 min; an expired
    lease is reclaimable.

    FB-27/FB-30: merge-ops are where the destructive git lives (rebase, ff-move of a ref), so a
    stream on a user-owned branch is withheld from any runner that hasn't advertised
    `user-branch` — same rule as the coding claim in next_job_v2."""
    from django.db.models import Q

    project = request.auth.project
    now = timezone.now()
    lease_until = now + timedelta(minutes=15)
    with transaction.atomic():
        xact_lock(4_000_001)

        ship_leased = RunSession.objects.filter(
            project=project,
            merge_state=RunSession.MergeState.SHIPPING,
            merge_lease_expires_at__gt=now,
        ).exists()

        claimable = (
            RunSession.objects.filter(
                project=project,
                auto_close=False,
                merge_state__in=[
                    RunSession.MergeState.SHIPPING,
                    RunSession.MergeState.SYNCING,
                    RunSession.MergeState.DELIVERING,
                ],
            )
            .filter(Q(merge_lease_expires_at__isnull=True) | Q(merge_lease_expires_at__lte=now))
            .select_for_update(skip_locked=True)
            .order_by('updated_at')
        )
        chosen = None
        runner_caps = api._runner_caps(caps)
        for s in claimable:
            if s.user_owned_branch and api.USER_BRANCH_CAP not in runner_caps:
                api.logger.warning(
                    '[devtools] project %s: withholding merge-op for stream %s from a runner '
                    'without the %r capability — it works on a user-owned branch. Update the '
                    'runner.',
                    project.id,
                    s.id,
                    api.USER_BRANCH_CAP,
                )
                continue
            if (
                s.merge_state == RunSession.MergeState.DELIVERING
                and delivery.DELIVER_CAP not in runner_caps
            ):
                continue  # a runner that predates the op would drop it and hold the lease
            if (
                s.merge_state == RunSession.MergeState.DELIVERING
                and s.deliver_as
                and delivery.DELIVER_AS_CAP not in runner_caps
            ):
                delivery.withhold_from_old_runner(s)
                continue
            if s.merge_state == RunSession.MergeState.SHIPPING:
                # Never hand out a second ship while one is already leased (merge queue).
                if ship_leased:
                    continue
                # A behind stream must NOT be shippable — it would merge a stale branch
                # (mirror of the user-facing ship_stream 'behind' 409 gate). Skip it.
                if s.behind_count > 0:
                    continue
            chosen = s
            break
        if chosen is None:
            return 204, None
        chosen.merge_lease_expires_at = lease_until
        chosen.save(update_fields=['merge_lease_expires_at'])

    return 200, MergeOpOut(
        op={
            RunSession.MergeState.SHIPPING: 'ship',
            RunSession.MergeState.DELIVERING: 'deliver',
        }.get(chosen.merge_state, 'sync'),
        **(
            delivery.claim_fields(chosen)
            if chosen.merge_state == RunSession.MergeState.DELIVERING
            else {}
        ),
        stream_id=chosen.id,
        base_branch=chosen.base_branch,
        # FB-3 chokepoint: a single value drives BOTH the runner's Sync (rebase-onto) and Ship
        # (ff-into) targets. A stream's target_branch overrides the project default; blank ⇒ default.
        default_branch=chosen.target_branch or project.default_branch,
        conflict_choice=chosen.conflict_choice or '',
        base_branch_is_user_owned=chosen.user_owned_branch,
        # Provider-aware, session-override-honouring — the SAME resolution the job claim
        # ships, so a merge on a GPT/Gemini project resolves its conflict model per
        # project on every plane (A4 follow-through).
        harness=api._harness_config(project, override=chosen.harness),
        requested_by=requester.names(delivery.named_tickets(chosen)),
    )


@router.post('/runner/merge-op-result/', response={200: None, 404: None}, auth=RunnerTokenAuth())
def merge_op_result(request, data: MergeOpResult):
    """Record the outcome of a Stream merge-op and release its lease.
    synced → idle + behind reset; conflict → CONFLICT + plain-language detail/options;
    shipped → SHIPPED + close the stream + bump siblings' behind_count; failed → idle."""
    from django.db.models import F

    project = request.auth.project
    try:
        stream = RunSession.objects.get(id=data.stream_id, project=project, auto_close=False)
    except RunSession.DoesNotExist:
        return 404, None
    # The runner retries this POST until it is confirmed, so a `shipped` it already
    # delivered can arrive again. The other outcomes only assign; this one counts (every
    # sibling goes one more behind), so the repeat is answered and applied to nothing.
    if data.outcome == 'shipped' and stream.merge_state in (
        RunSession.MergeState.SHIPPED,
        RunSession.MergeState.SHIPPED_TO_BRANCH,
    ):
        return 200, None
    now = timezone.now()
    stream.merge_lease_expires_at = None
    if data.op == 'deliver':
        delivery.record_result(stream.id, data)
        return 200, None
    if data.outcome == 'synced':
        stream.merge_state = RunSession.MergeState.IDLE
        stream.behind_count = 0
        stream.last_main_sha = data.last_main_sha or stream.last_main_sha
        stream.conflict_detail = ''
        stream.conflict_options = []
        stream.conflict_choice = ''
        stream.merge_note = ''
    elif data.outcome == 'conflict':
        stream.merge_state = RunSession.MergeState.CONFLICT
        stream.conflict_detail = data.conflict_detail or ''
        stream.conflict_options = data.conflict_options or []
        stream.merge_note = ''
    elif data.outcome == 'shipped':
        # FB-3: a ship into a NON-default target gets its own terminal state so it never reads as
        # "in main" (the X→main step is the user's). Blank target_branch == default ⇒ plain SHIPPED.
        shipped_target = stream.target_branch or project.default_branch
        is_branch = bool(stream.target_branch) and stream.target_branch != project.default_branch
        # FB-27/FB-30: a user-owned branch ships by opening a PULL REQUEST, so nothing has landed
        # in the target yet — never the plain SHIPPED state, which reads as "it's in main", even
        # when the target IS the default branch. The runner's note carries the PR URL.
        stream.merge_state = (
            RunSession.MergeState.SHIPPED_TO_BRANCH
            if (is_branch or stream.user_owned_branch)
            else RunSession.MergeState.SHIPPED
        )
        stream.status = RunSession.Status.CLOSED
        stream.closed_at = now
        stream.last_main_sha = data.last_main_sha or stream.last_main_sha
        # A PR-delivered ship keeps its note: it is the only place the PR URL is surfaced.
        # So does a ship that only moved a branch in the person's own folder (the runner
        # says so; a ship that reached the remote sends none): `StreamOut.ship_note`.
        stream.merge_note = data.note or ''
        if stream.merge_note and not stream.user_owned_branch:
            stream.merge_note += delivery.unmerged_prs(stream)
        # FB-3: coordination is PER-TARGET-BRANCH. Only siblings sharing THIS stream's target are
        # now behind (a ship into X doesn't move main, and vice-versa). Grouping is the same one
        # filter for both directions: same-target streams must re-Sync onto the new tip (positive),
        # different-target streams must NOT be falsely marked behind (negative). Blank target_branch
        # == the project default. (Coarse signal; the runner recomputes the exact count on Sync.)
        siblings = RunSession.objects.filter(
            project=project,
            auto_close=False,
            status=RunSession.Status.ACTIVE,
        ).exclude(id=stream.id)
        if shipped_target == project.default_branch:
            siblings = siblings.filter(
                Q(target_branch='') | Q(target_branch=project.default_branch)
            )
        else:
            siblings = siblings.filter(target_branch=shipped_target)
        siblings.update(behind_count=F('behind_count') + 1)
        # A same-target sibling queued/leased for SHIP is now behind — drop it back to idle so its
        # runner-facing claimability and the user-facing ship gate agree (Sync, then Ship again).
        siblings.filter(
            merge_state=RunSession.MergeState.SHIPPING,
            behind_count__gt=0,
        ).update(merge_state=RunSession.MergeState.IDLE, merge_lease_expires_at=None)
    else:  # 'failed'
        stream.merge_state = RunSession.MergeState.IDLE
        # The runner's plain reason is the only thing the room can show (RoomBar's failed-op
        # note): a ship that opened no pull request must never be a silent no-op (R133).
        stream.merge_note = data.note or ''
    stream.save()
    return 200, None
