"""Run list, run detail, and cancel-and-detach.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.
"""

from django.utils import timezone
from ninja.errors import HttpError

from .api_workflow_ns import aw
from .models import NodeRun, WorkflowRun, WorkflowRunCallback
from .schemas import WorkflowRunDetail, WorkflowRunRow

router = aw.router


# --- runs --------------------------------------------------------------------


@router.get('/runs/', response=list[WorkflowRunRow])
def list_workflow_runs(
    request, project_id: int, definition_id: int | None = None, limit: int | None = None
):
    project = aw._get_project(request, project_id)
    runs = WorkflowRun.objects.filter(project=project).prefetch_related('node_runs')
    if definition_id is not None:
        runs = runs.filter(definition_id=definition_id)
    runs = runs.order_by('-created_at')  # newest first
    if limit is not None and limit > 0:
        runs = runs[:limit]
    return [aw._run_row(r) for r in runs]


@router.get('/runs/{run_id}/', response=WorkflowRunDetail)
def get_workflow_run(request, run_id: int, trace: str | None = None):
    """The run as always — plus, with `?trace=<node_id>`, that ONE step's trace on its
    row (every other row unchanged). The dock fetches a finished step once and polls a
    live one; the run panel's 5 s poll never asks, so it never pays for traces."""
    run = aw._owned_run(request, run_id)
    node_runs = list(run.node_runs.all())
    if trace is not None and not any(nr.node_id == trace for nr in node_runs):
        raise HttpError(404, f'no step {trace!r} in this run')
    return {
        **aw._run_row(run),
        'node_runs': [aw._node_run_row(nr, with_trace=nr.node_id == trace) for nr in node_runs],
    }


@router.post('/runs/{run_id}/cancel/', response=WorkflowRunDetail)
def cancel_workflow_run(request, run_id: int):
    """Stop a non-terminal run (running or awaiting_approval). Cancelled is
    terminal and honest (R12) — it never presents as succeeded, and resume paths
    skip it. A run parked on a coding launch (launch_run wait) is
    CANCEL-AND-DETACH: the pending WorkflowRunCallback is expired so the finishing
    coding Run can't claim+resume this workflow, but the child devtools coding Run
    keeps running and may still deliver its PR/branch — cancelling stops only this
    workflow. 409 on an already-terminal run."""
    run = aw._owner_run(request, run_id)
    updated = WorkflowRun.objects.filter(
        id=run.id,
        status__in=WorkflowRun.NON_TERMINAL_STATUSES,
    ).update(status=WorkflowRun.Status.CANCELLED, completed_at=timezone.now())
    if not updated:  # already settled — never overwrite a real terminal status
        run.refresh_from_db()
        raise HttpError(409, f'run is {run.status} — already finished')
    # Parked nodes are skipped; a RUNNING node is left alone — the engine's
    # cooperative check settles it at the next node boundary.
    run.node_runs.filter(status=NodeRun.Status.AWAITING_APPROVAL).update(
        status=NodeRun.Status.SKIPPED, completed_at=timezone.now()
    )
    WorkflowRunCallback.objects.filter(
        workflow_run=run,
        state=WorkflowRunCallback.State.PENDING,
    ).update(state=WorkflowRunCallback.State.EXPIRED, fired_at=timezone.now())
    run = aw._owned_run(request, run.id)
    return {**aw._run_row(run), 'node_runs': [aw._node_run_row(nr) for nr in run.node_runs.all()]}
