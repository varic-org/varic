"""The boxes half of the ops console: every workspace's boxes, and the work queued for them.

Read-only, on `api.router` (staff session, fail-closed), imported at the bottom of `api.py` so
these routes register after the runner ones. Like the fleet rollup, the needs-attention set is
derived HERE, once, so the console renders a verdict rather than re-deriving thresholds.

No token of any kind leaves this module: `BoxOut` has no field that could carry one.
"""

from datetime import timedelta

from django.db.models import Count, Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from ninja.errors import HttpError

from core import release
from devtools import box_code
from devtools.host_work import MIN_FREE_GB
from devtools.models import HostWork, WorkerHost
from devtools.readiness import seen_at

from .api import _iso, router
from .schemas import BoxAttentionOut, BoxFleetOut, BoxOut, HostWorkRowOut

State = HostWork.State

#: A unit queued longer than this is on the worklist: nothing has picked it up.
WAITING_ALERT_S = 10 * 60
#: How far back a lost unit still counts against its box.
LOST_WINDOW = timedelta(hours=24)

_RANK = {'failed': 0, 'stale': 1, 'waiting': 2}
_STATES = {
    'active': [State.QUEUED, State.RUNNING],
    **{s: [s] for s in State.values},
}


def _status(host, now) -> tuple[str, str]:
    if not host.enabled:
        return 'disabled', 'Disabled'
    if host.last_seen_at is None:
        return 'never_seen', 'Never connected'
    if box_code.online(host):
        return 'online', 'Online'
    return 'offline', 'Offline'


def _version_state(host, server: str) -> str:
    return 'unknown' if host.observed_at is None else release.skew(host.agent_version, server)


def _drift(host, server: str) -> str:
    """Why this box does not run its server's release ('' when it does, or cannot tell yet).
    One version for server and boxes: a box behind, ahead (an agent from before that rule
    said 1.0.0) or naming none is reinstalled from this server."""
    if not server or host.observed_at is None:
        return ''
    got = release.parse(host.agent_version)
    if got is None:
        named = host.agent_version or 'unknown'
        return f'agent version {named} — reinstall it to run v{server}'
    want = release.parse(server)
    if got < want:
        return f"agent {host.agent_version} behind the server's {server}"
    if got > want:
        return f"agent {host.agent_version} ahead of the server's {server} — reinstall it"
    return ''


def _minutes(seconds: float) -> str:
    return f'{int(seconds // 60)}m'


def _box_attention(host, out: BoxOut, server: str, lost: int, now) -> list[BoxAttentionOut]:
    def item(tag, severity, reason):
        return BoxAttentionOut(
            key=f'box-{host.id}-{tag}',
            subject=host.name,
            workspace_name=out.workspace_name,
            status_label=out.status_label,
            reason=reason,
            severity=severity,
        )

    items = []
    if out.status == 'never_seen':
        items.append(item('never', 'waiting', 'has not checked in since it was added'))
    elif out.status == 'offline':
        age = _minutes((now - seen_at(host)).total_seconds())
        items.append(item('offline', 'failed', f'offline — last seen {age} ago'))
    if host.observed_at is not None and host.disk_free_gb < MIN_FREE_GB:
        items.append(
            item(
                'disk',
                'failed',
                f'{host.disk_free_gb} GB free — it refuses work below {MIN_FREE_GB} GB',
            )
        )
    if lost:
        items.append(item('lost', 'failed', f'{lost} unit(s) lost in the last 24h'))
    drift = _drift(host, server)
    if drift:
        severity = 'failed' if out.version_state == 'incompatible' else 'stale'
        items.append(item('drift', severity, drift))
    return items


def _waiting_attention(work, now) -> BoxAttentionOut:
    waited = _minutes((now - work.created_at).total_seconds())
    reason = f'{work.get_kind_display()} — queued {waited}'
    if work.reason:
        reason = f'{reason}: {work.reason}'
    return BoxAttentionOut(
        key=f'work-{work.id}',
        subject=work.project.name if work.project else 'No project',
        workspace_name=work.workspace.name if work.workspace else '',
        status_label='Waiting',
        reason=reason,
        severity='waiting',
    )


@router.get('/boxes', response=BoxFleetOut)
def list_boxes(request):
    now = timezone.now()
    hosts = list(
        # Servers only: "This computer" is the desktop app's own machine, not a fleet box.
        WorkerHost.objects.filter(this_computer=False)
        .select_related('workspace')
        .annotate(
            running=Count('work', filter=Q(work__state=State.RUNNING), distinct=True),
            lost=Count(
                'work',
                filter=Q(work__error_kind='host_lost', work__ended_at__gte=now - LOST_WINDOW),
                distinct=True,
            ),
            project_count=Count(
                'projects', filter=Q(projects__deleted_at__isnull=True), distinct=True
            ),
        )
        .order_by('workspace__name', 'name')
    )
    # A move unit waits for the box it is PINNED to, whatever box the project is on now.
    queued = dict(
        HostWork.objects.filter(state=State.QUEUED)
        .annotate(box=Coalesce('pinned_to', 'project__box'))
        .filter(box__isnull=False)
        .values_list('box')
        .annotate(n=Count('id'))
    )
    server = release.version_or_empty()

    boxes, attention, differ = [], [], 0
    for host in hosts:
        status, label = _status(host, now)
        out = BoxOut(
            id=host.id,
            name=host.name,
            workspace_id=host.workspace_id,
            workspace_name=host.workspace.name if host.workspace else '',
            runs_on=host.workspace.runs_on if host.workspace else '',
            status=status,
            status_label=label,
            enabled=host.enabled,
            os=host.os,
            # The freshest sign of life, the stamp the checklist and the picker read too.
            last_seen_at=_iso(seen_at(host)),
            observed_at=_iso(host.observed_at),
            agent_version=host.agent_version,
            version_state=_version_state(host, server),
            runner_version=host.runner_version,
            isolation_ok=bool(host.isolation.get('ok')),
            disk_free_gb=host.disk_free_gb,
            max_concurrent=host.max_concurrent,
            running=host.running,
            queued=queued.get(host.id, 0),
            project_count=host.project_count,
            last_error=host.last_error,
        )
        boxes.append(out)
        attention += _box_attention(host, out, server, host.lost, now)
        differ += bool(_drift(host, server))

    stuck = HostWork.objects.filter(
        state=State.QUEUED, created_at__lt=now - timedelta(seconds=WAITING_ALERT_S)
    ).select_related('project', 'workspace')
    attention += [_waiting_attention(w, now) for w in stuck]
    attention.sort(key=lambda a: (_RANK[a.severity], a.subject, a.key))
    return BoxFleetOut(
        boxes=boxes,
        needs_attention=attention,
        generated_at=now.isoformat(),
        server_version=server,
        versions_differ=differ,
    )


@router.get('/host-work', response=list[HostWorkRowOut])
def list_host_work(request, state: str = 'active', limit: int = 200):
    """The box work queue. `state` is one unit state, or `active` (queued and running)."""
    if state not in _STATES:
        raise HttpError(400, f'unknown state: {state}')
    now = timezone.now()
    order = 'id' if state in ('active', State.QUEUED, State.RUNNING) else '-id'
    rows = (
        HostWork.objects.filter(state__in=_STATES[state])
        .select_related('project', 'workspace', 'host', 'pinned_to')
        .order_by(order)[:limit]
    )
    return [
        HostWorkRowOut(
            id=w.id,
            kind=w.kind,
            state=w.state,
            project_id=w.project_id,
            project_name=w.project.name if w.project else '',
            workspace_name=w.workspace.name if w.workspace else '',
            box=getattr(w.host or w.pinned_to, 'name', ''),
            attempt=w.attempt,
            phase=w.phase,
            error_kind=w.error_kind,
            reason=w.reason,
            cancel_requested=w.cancel_requested,
            created_at=w.created_at.isoformat(),
            claimed_at=_iso(w.claimed_at),
            ended_at=_iso(w.ended_at),
            lease_expires_at=_iso(w.lease_expires_at),
            waiting_seconds=(
                int((now - w.created_at).total_seconds()) if w.state == State.QUEUED else None
            ),
        )
        for w in rows
    ]
