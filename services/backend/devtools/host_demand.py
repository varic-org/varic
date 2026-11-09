"""Ticket and scan units are DERIVED at claim time, never enqueued.

A setup unit exists because somebody pressed a button. A ticket unit exists because the
project has work a runner could claim right now -- and that is a question about the ticket
table, not a row somebody remembered to write. So a box polling H3 is handed a unit for one of
its own projects when (and only when):

  * `VARIC_BOX_EXECUTION` is on, the agent speaks protocol 2, and its workspace runs on boxes;
  * the project is THIS box's (`project.box`), not opted out, not deleted;
  * the same predicate the runner claim uses says there is something to claim
    (`ticket_claimability.tickets_claimable`; for scans, `/runner/next-scan/`'s refusals);
  * no unit of that kind is already active for the project -- the database says so too
    (`one_active_unit_per_project_kind`);
  * the last unit did not just end. A runner that left idle is not restarted until a ticket
    is queued after it left, and no unit is restarted within `COOLDOWN_S` of the last one
    ending -- otherwise a queued-but-stuck ticket starts a runner every poll.

Runs inside `host_work.claim`'s transaction, under its per-workspace advisory lock, so the
"no active unit" read and the insert cannot interleave with another box's claim.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db.models import Max
from django.utils import timezone

from .host_work import LEASE_S
from .models import DevToolsTicket, HostWork, ProjectRulebook, Workspace

Kind = HostWork.Kind
State = HostWork.State

#: No unit of a kind starts within this long of the project's last one of that kind ending.
COOLDOWN_S = 60

#: The runner lanes each process kind serves (`services/runner/session_mode.py` LANES).
LANES = {Kind.TICKETS: ['tickets'], Kind.RULEBOOK_SCAN: ['scan']}

#: Runs one ticket runner may hold at once.
MAX_CONCURRENCY = 2


def lanes_for(kind: str) -> list[str]:
    return list(LANES.get(kind, []))


def _cooling(project, kind: str, now) -> bool:
    last = (
        HostWork.objects.filter(project=project, kind=kind, ended_at__isnull=False)
        .order_by('-ended_at')
        .first()
    )
    if last is None:
        return False
    if last.ended_at > now - timedelta(seconds=COOLDOWN_S):
        return True
    if kind == Kind.TICKETS and (last.result or {}).get('idle'):
        newest = DevToolsTicket.objects.filter(project=project, status='queued').aggregate(
            at=Max('updated_at')
        )['at']
        return newest is None or newest <= last.ended_at
    return False


def _scan_pending(project) -> bool:
    """`/runner/next-scan/`'s refusals, in its order."""
    from . import api

    if project.execution_mode == project.ExecutionMode.LOCAL or not project.rulebook_enabled:
        return False
    rulebook = ProjectRulebook.objects.filter(project=project).first()
    if rulebook is None or rulebook.scan_state != 'pending':
        return False
    return api.scan_claimable(project)


def _wanted(project, kind: str) -> bool:
    from .ticket_claimability import tickets_claimable

    if kind == Kind.TICKETS:
        return tickets_claimable(project)
    return _scan_pending(project)


def boxes_run_units(workspace_id) -> bool:
    """This workspace's boxes are handed tickets and scans. `derive` and every screen that says
    a box will pick a scan up read this one answer, so a screen cannot promise what the claim
    refuses."""
    return bool(
        settings.VARIC_BOX_EXECUTION
        and Workspace.objects.filter(pk=workspace_id, runs_on=Workspace.RunsOn.BOX).exists()
    )


def derive(host, kinds, protocol: int):
    """A new RUNNING process unit for this box, or None. At most one per call: the caller
    already counted this box's in-flight work against `max_concurrent`."""
    if protocol < 2 or host.this_computer:
        # On this computer tickets and scans are claimed by each project's own runner.
        return None
    kinds = [k for k in (Kind.TICKETS, Kind.RULEBOOK_SCAN) if k in set(kinds)]
    if not kinds or not boxes_run_units(host.workspace_id):
        return None

    now = timezone.now()
    projects = host.authorised_projects().filter(workspace_id=host.workspace_id).order_by('id')
    for kind in kinds:
        busy = set(
            HostWork.objects.filter(
                project__box=host, kind=kind, state__in=[State.QUEUED, State.RUNNING]
            ).values_list('project_id', flat=True)
        )
        for project in projects:
            if project.id in busy or _cooling(project, kind, now) or not _wanted(project, kind):
                continue
            return HostWork.objects.create(
                project=project,
                workspace_id=host.workspace_id,
                kind=kind,
                state=State.RUNNING,
                host=host,
                claimed_at=now,
                lease_expires_at=now + timedelta(seconds=LEASE_S),
            )
    return None
