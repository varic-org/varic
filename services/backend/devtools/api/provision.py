"""The project's execution status, owner-facing.

`router` IS api.py's router, so these routes register on import; api.py imports the split
modules last, and that import order is the route-registration order. Every shared name is read
as `api.<name>` - one address per helper, and never a by-value import, so a test that patches it
on `devtools.api` reaches the real call site.

The fleet this module once provisioned is gone: a cloud project runs on its workspace's box. The
route names and the `RunnerInstanceOut` shape are kept because installed desktops forward them
(`orchestrator/web_credentials.py`) and the web pane reads them.
"""

from .. import api, box_code, local_box
from ..models import DevToolsTicket, HostWork, RunJob, RunSession
from ..readiness import seen_at
from ..schemas import RunnerInstanceOut

router = api.router


def _runner_activity(project, up: bool) -> str:
    """Human one-liner for what the runner is doing RIGHT NOW. Owner-facing only.
    A RUNNING job wins; else an in-flight stream merge-op; else 'Idle' when up."""
    # A RUNNING job whose ticket already finished is a leftover (a killed runner's job waits
    # out its lease while the requeued run lands): the ticket's own state is the truth.
    job = (
        RunJob.objects.filter(project=project, status=RunJob.Status.RUNNING)
        .exclude(ticket__status__in=[DevToolsTicket.Status.DONE, DevToolsTicket.Status.BLOCKED])
        .order_by('-claimed_at')
        .first()
    )
    if job is not None:
        return f'Running ticket {job.ticket_id}'
    MergeState = RunSession.MergeState
    sess = (
        RunSession.objects.filter(
            project=project, merge_state__in=[MergeState.SYNCING, MergeState.SHIPPING]
        )
        .order_by('-updated_at')
        .first()
    )
    if sess is not None:
        return 'Syncing changes' if sess.merge_state == MergeState.SYNCING else 'Shipping to main'
    return 'Idle' if up else ''


def _box_label(box, online: bool) -> str:
    if box is None:
        return 'No worker assigned'
    if not box.enabled:
        return 'Worker disabled'
    if online:
        return 'Online'
    if box.last_seen_at is None:
        return 'Waiting for the worker to connect'
    return 'Offline'


def _box_status(project) -> RunnerInstanceOut:
    """The same shape, answered by the project's box. `desired` is absent: it was the fleet's
    intent, and saying absent keeps an old client's Stop/Restart buttons off the pane."""
    box = project.box
    online = box_code.online(box)
    work = (
        HostWork.objects.filter(project=project, state=HostWork.State.RUNNING)
        .order_by('-claimed_at')
        .first()
    )
    activity = _runner_activity(project, online)
    # A tickets unit with no running job is the session idling before it exits: that is Idle.
    if work is not None and work.kind != HostWork.Kind.TICKETS and activity in ('', 'Idle'):
        activity = work.get_kind_display()
    seen = seen_at(box) if box else None
    return RunnerInstanceOut(
        state='up' if online else 'pending',
        up=online,
        desired='absent',
        desired_generation=0,
        observed_generation=0,
        systemd_active=online,
        healthy=bool(box and box.isolation.get('ok')),
        last_status_at=seen.isoformat() if seen else None,
        last_error=box.last_error if box else '',
        host=box.name if box else '',
        slug='',
        max_attempts=0,
        status_label=_box_label(box, online),
        serving=online and work is not None,
        activity=activity,
    )


LOCAL_LABEL = 'Local execution — no cloud runner'
NO_CONTROLS_LABEL = (
    "Your worker runs this project's tickets on its own, so there is nothing to retry, stop, "
    'start or restart here.'
)


HERE_UP_LABEL = 'Running on this computer'
HERE_DOWN_LABEL = 'Not running on this computer'


def _here_status(project) -> RunnerInstanceOut:
    """The same shape for a project whose runner is on this computer: up while that runner
    is polling (`local_box.runner_live`: within the last minute, not the ten the hosted
    offline warning allows). Nothing here starts or stops it, so `desired` stays absent."""
    seen = local_box.runner_seen_at(project)
    up = local_box.runner_live(project)
    return RunnerInstanceOut(
        state='up' if up else 'pending',
        up=up,
        desired='absent',
        desired_generation=0,
        observed_generation=0,
        systemd_active=up,
        healthy=up,
        last_status_at=seen.isoformat() if seen else None,
        last_error='',
        host=project.box.name,
        slug='',
        max_attempts=0,
        status_label=HERE_UP_LABEL if up else HERE_DOWN_LABEL,
        activity=_runner_activity(project, up),
    )


def _status(project) -> RunnerInstanceOut:
    if local_box.runs_here(project):
        return _here_status(project)
    if project.execution_mode == project.ExecutionMode.LOCAL:
        return RunnerInstanceOut(
            state='pending',
            up=False,
            desired='absent',
            desired_generation=0,
            observed_generation=0,
            systemd_active=False,
            healthy=False,
            last_status_at=None,
            last_error='',
            host='',
            slug='',
            max_attempts=0,
            status_label=LOCAL_LABEL,
        )
    return _box_status(project)


@router.get('/projects/{project_id}/runner/', response=RunnerInstanceOut)
def get_runner_status(request, project_id: int):
    """Owner-facing status (SessionAuth), from the project's box."""
    return _status(api.get_project_or_404(request, project_id))


# ── Shape-stable no-ops ──────────────────────────────────────────────────────
# Installed desktops still call these four, and a 404 there reads as a broken app. Each
# answers the current status with a sentence saying why there is nothing to do.


def _no_op(request, project_id: int) -> RunnerInstanceOut:
    out = _status(api.get_owned_project_or_404(request, project_id))
    out.status_label = NO_CONTROLS_LABEL
    return out


@router.post('/projects/{project_id}/runner/retry/', response=RunnerInstanceOut)
def retry_runner(request, project_id: int):
    return _no_op(request, project_id)


@router.post('/projects/{project_id}/runner/stop/', response=RunnerInstanceOut)
def stop_project_runner(request, project_id: int):
    return _no_op(request, project_id)


@router.post('/projects/{project_id}/runner/start/', response=RunnerInstanceOut)
def start_project_runner(request, project_id: int):
    return _no_op(request, project_id)


@router.post('/projects/{project_id}/runner/restart/', response=RunnerInstanceOut)
def restart_project_runner(request, project_id: int):
    return _no_op(request, project_id)
