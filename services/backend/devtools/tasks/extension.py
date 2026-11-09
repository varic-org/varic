"""The extension TTL reaper: a Build nobody ran to completion fails LOUDLY.

Gap A of the local-execution un-gate (2026-08-29). A local project's envelope ticket
waits for the CUSTOMER'S varic-runner, and when that runner is off nothing else will
ever move it — the panel showed "pending" forever. This task is what notices, and it
is the reaper D-A1's reversal clause required before the un-gate could land.

Shape (hardened same day, adversarial review):

  * The predicate is PENDING LEDGER ROWS on a past-TTL build — settling them is the
    idempotency marker — over envelope tickets still 'queued' OR parked 'ready' (the
    lease reaper's retry cap parks there; a queued-only predicate would skip a capped
    build forever).
  * The queued→ready flip is a CAS inside the settle transaction: a claim landing
    mid-sweep blocks the flip on its row lock, the flip then matches 0 rows, and the
    build is skipped — the live run keeps its marks. A settle that raises rolls the
    flip back, so the build is retried next sweep instead of stranding half-done.
  * Callback expiry runs AFTER the settle commits (it can resume a workflow — work
    that must not run inside a transaction). If this process dies in that window the
    2h launch-callback reaper is the backstop: it defers only while the ticket is
    'queued', and the ticket is 'ready' by then.

Re-exported from `tasks`; reaches back through `tasks_ns.tasks`. The task name is
pinned to `devtools.tasks.*` like every sibling's, so the beat row (migration 0104)
keeps addressing it. Stays on the DEFAULT queue.
"""

from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from ..extension import assets as extension_assets
from .ns import tasks

#: How long an accepted build's envelope may sit unfinished before the reaper settles
#: it visibly. 24h — long enough for "the laptop was closed overnight", short enough
#: that nobody watches a pending panel for days.
EXTENSION_UNCLAIMED_TTL = timedelta(hours=24)

# The reason a designer reads on every settled mark, chosen per
# (ever-claimed × execution-mode): a cloud customer is never told to check
# varic-runner (they don't run one), and a build a runner STARTED is never called
# unclaimed. Ever-claimed = the ticket has RunJob rows (each claim mints one).
REASON_LOCAL_UNCLAIMED = (
    'No runner picked this build up within 24h — check that varic-runner is running '
    'for this project, then press Build again.'
)
REASON_LOCAL_ABANDONED = (
    'A runner started this build but did not finish within 24h — check varic-runner '
    "on this project's machine, then press Build again."
)
REASON_CLOUD_UNCLAIMED = (
    'This build did not start within 24h — press Build again; if it happens again, contact support.'
)
REASON_CLOUD_ABANDONED = (
    'This build started but did not finish within 24h — press Build again; if it '
    'happens again, contact support.'
)


def _reason(ticket) -> str:
    from devtools.models import Project, RunJob

    claimed = RunJob.objects.filter(ticket_id=ticket.id).exists()
    if ticket.project.execution_mode == Project.ExecutionMode.LOCAL:
        return REASON_LOCAL_ABANDONED if claimed else REASON_LOCAL_UNCLAIMED
    return REASON_CLOUD_ABANDONED if claimed else REASON_CLOUD_UNCLAIMED


def _reap_one(ticket, build) -> bool:
    """Settle one stale build. True only when THIS call settled it."""
    from agentbuilder.models import WorkflowRunCallback
    from agentbuilder.tasks import expire_launch_callback
    from devtools.extension import verdicts as extension_verdicts
    from devtools.models import DevToolsTicket, ExtensionVerdict

    if not ExtensionVerdict.objects.filter(
        build=build, decision=ExtensionVerdict.Decision.PENDING
    ).exists():
        return False  # already settled — by a completion or an earlier sweep
    reason = _reason(ticket)
    try:
        with transaction.atomic():
            # ONE CAS over both sweep states — queued AND ready. A claim transaction
            # holds the row lock, so this blocks until it commits and then matches 0
            # rows: the run owns the marks now. READY needs the guard as much as
            # QUEUED (ready→queued→in_progress is a live path — run_ticket), and
            # READY→READY still matches 1 row, so parked builds keep settling.
            flipped = DevToolsTicket.objects.filter(
                id=ticket.id,
                status__in=(DevToolsTicket.Status.QUEUED, DevToolsTicket.Status.READY),
            ).update(status=DevToolsTicket.Status.READY, updated_at=timezone.now())
            if not flipped:
                return False
            summary = extension_verdicts.record_mark_results(build, [], no_outcome_reason=reason)
    except Exception:
        tasks.logger.exception(
            '[devtools] extension reaper: build %s could not be settled — the flip rolled '
            'back with it; retried next sweep',
            build.build_id,
        )
        return False
    # After the commit, never inside it: expiring a callback can resume a workflow.
    # Crash window backstop: the 2h launch reaper no longer defers (ticket left
    # 'queued') and expires the callback itself.
    for cb in WorkflowRunCallback.objects.filter(
        ticket_id=ticket.id, state=WorkflowRunCallback.State.PENDING
    ):
        expire_launch_callback(cb, reason)
    tasks.logger.warning(
        '[devtools] extension build %s (project %s): envelope %s ran nothing to completion '
        'within 24h — %s mark(s) settled no_outcome. %s',
        build.build_id,
        build.project_id,
        ticket.id,
        summary.get('no_outcome', 0),
        reason,
    )
    return True


@shared_task(name='devtools.tasks.reap_stale_extension_builds')
def reap_stale_extension_builds():
    """Every 10 min (beat, migration 0104): settle builds whose pending marks nobody
    is going to report — see the module docstring for the exact predicate."""
    from devtools.models import DevToolsTicket, ExtensionBuild

    cutoff = timezone.now() - EXTENSION_UNCLAIMED_TTL
    reaped = 0
    for ticket in DevToolsTicket.objects.filter(
        id__startswith='EXT-',
        status__in=(DevToolsTicket.Status.QUEUED, DevToolsTicket.Status.READY),
    ).select_related('project'):
        build = ExtensionBuild.objects.filter(
            project=ticket.project, build_id=ticket.id[len('EXT-') :], created_at__lt=cutoff
        ).first()
        if build is None:
            continue  # younger than the TTL (or a ticket with no build behind it)
        if _reap_one(ticket, build):
            reaped += 1
    return f'reaped {reaped} unclaimed extension build(s)'


@shared_task(name='devtools.sweep_unclaimed_extension_assets')
def sweep_unclaimed_extension_assets():
    """Delete crops no packet ever claimed.

    ORPHANS ARE NEW, and they are the price of upload-first. Under the old shape an asset
    could not exist without a build, so the build's CASCADE was the entire lifecycle. Now a
    designer can crop three elements, never press Build, close the tab — and those bytes
    have nothing pointing at them and no one coming back for them.

    `build__isnull=True` IS the definition of unclaimed: `claim_for_build` sets it the
    moment a packet names the asset, so anything still null past the TTL was never named.
    Row-by-row rather than a bulk `.delete()` on purpose — the `post_delete` receiver is
    what removes the FILE, and a queryset delete fires it per instance anyway, but the loop
    keeps the count honest when one file is already gone.

    The TTL is generous (UNCLAIMED_TTL_HOURS) because the failure it guards is cheap disk
    and the failure it must NOT cause is deleting a crop out from under a designer who is
    still marking up.
    """
    from ..models import ExtensionAsset

    cutoff = timezone.now() - timedelta(hours=extension_assets.UNCLAIMED_TTL_HOURS)
    stale = ExtensionAsset.objects.filter(build__isnull=True, created_at__lt=cutoff)
    swept = 0
    for asset in stale.iterator():
        asset.delete()  # post_delete takes the file with it
        swept += 1
    return f'swept {swept} unclaimed extension asset(s)'
