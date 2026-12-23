"""Ownership lookups and the row shapes every workflow route answers with.

No routes: this is the shared surface the route modules read as `aw.<name>`.
"""

from ninja.errors import HttpError

from devtools.api import get_owned_project_or_404, owned_q
from devtools.models import Project

from . import metrics
from .api_workflow_ns import aw
from .models import NodeRun, WorkflowDefinition, WorkflowRun

# --- helpers -----------------------------------------------------------------

# Thin alias: the canonical definition is Project.access_q (devtools.models), so
# owner-or-accepted-team-member is stated once for the whole backend.
_project_access_q = Project.access_q


def _get_project(request, project_id: int) -> Project:
    try:
        return (
            Project.objects.filter(aw._project_access_q(request.user)).distinct().get(id=project_id)
        )
    except Project.DoesNotExist:
        raise HttpError(404, 'Project not found')


def _get_owned_project(request, project_id: int) -> Project:
    return get_owned_project_or_404(request, project_id)


def _owned_def(request, def_id: int) -> WorkflowDefinition:
    try:
        return (
            WorkflowDefinition.objects.filter(
                aw._project_access_q(request.user, 'project__'),
            )
            .distinct()
            .get(id=def_id)
        )
    except WorkflowDefinition.DoesNotExist:
        raise HttpError(404, 'Workflow not found')


def _owned_run(request, run_id: int) -> WorkflowRun:
    try:
        return (
            WorkflowRun.objects.prefetch_related('node_runs')
            .filter(
                aw._project_access_q(request.user, 'project__'),
            )
            .distinct()
            .get(id=run_id)
        )
    except WorkflowRun.DoesNotExist:
        raise HttpError(404, 'Run not found')


def _owner_run(request, run_id: int) -> WorkflowRun:
    try:
        return (
            WorkflowRun.objects.prefetch_related('node_runs')
            .filter(owned_q(request.user, 'project__'))
            .distinct()
            .get(id=run_id)
        )
    except WorkflowRun.DoesNotExist:
        raise HttpError(404, 'Run not found')


def _def_row(d: WorkflowDefinition) -> dict:
    return {
        'id': d.id,
        'name': d.name,
        'version': d.version,
        'is_active': d.is_active,
        'nodes': d.nodes,
        'edges': d.edges,
    }


def _node_run_row(nr: NodeRun, with_trace: bool = False) -> dict:
    """`trace` is deliberately NOT here unless asked for: the 5 s run poll must not
    re-download every step's trace every tick. The dock asks for ONE step's with
    `?trace=<node_id>`."""
    row = {
        'id': nr.id,
        'node_id': nr.node_id,
        'node_type': nr.node_type,
        'status': nr.status,
        'inputs': nr.inputs,
        'outputs': nr.outputs,
        'error': nr.error,
        'latency_ms': nr.latency_ms,
        'metrics': metrics.summarize(nr.trace),
    }
    if with_trace:
        row['trace'] = nr.trace or []
    return row


def _failure_reason(nr: NodeRun) -> str:
    """One-liner for a failed node: '<node id> · <ticket if any>: <message>'."""
    outputs = nr.outputs or {}
    # A REPEATED step's outputs are a LIST of per-item results, and a failing item carries
    # its error in place. Take the first failing one rather than assuming a dict — calling
    # .get() on a list raises AttributeError inside the run-detail route, which 500s the
    # whole page AFTER the run already happened.
    if isinstance(outputs, list):
        outputs = next((o for o in outputs if isinstance(o, dict) and o.get('error')), {}) or {}
    if not isinstance(outputs, dict):
        outputs = {}
    err = outputs.get('error') or {}
    ticket = outputs.get('ticket_id') or err.get('ticket_id') or ''
    message = (nr.error or err.get('message') or 'failed').strip()
    head = f'{nr.node_id} · {ticket}' if ticket else nr.node_id
    return f'{head}: {message}'[:300]


def _node_tallies(run: WorkflowRun) -> tuple:
    """(ok_count, failed_count, reason) off the prefetched node_runs — no N+1.
    `reason` describes the FIRST failed node (NodeRun ordering is created_at asc)."""
    node_runs = list(run.node_runs.all())
    ok = sum(1 for nr in node_runs if nr.status == NodeRun.Status.DONE)
    failed = [nr for nr in node_runs if nr.status == NodeRun.Status.FAILED]
    return ok, len(failed), (aw._failure_reason(failed[0]) if failed else '')


def _run_row(run: WorkflowRun) -> dict:
    ok_count, failed_count, reason = aw._node_tallies(run)
    # From the traces, not the column: six places like the node sums and the local plane;
    # the four-place column stays for DB queries (NODE_OBSERVABILITY_PLAN PR-2 §7).
    total = metrics.run_total(run)
    return {
        'id': run.id,
        'status': run.status,
        'definition_id': run.definition_id,
        'trigger_payload': run.trigger_payload,
        'error': run.error,
        'node_run_count': len(run.node_runs.all()),
        'started_at': run.started_at.isoformat() if run.started_at else None,
        'completed_at': run.completed_at.isoformat() if run.completed_at else None,
        'reason': reason,
        'ok_count': ok_count,
        'failed_count': failed_count,
        'cost_usd': None if total is None else float(total),
    }


def _last_run_summary(run: WorkflowRun) -> dict:
    """One-liner for the LAST RUN chip. Best-effort: never raises — a missing piece
    degrades to a generic label rather than 500ing the whole list."""
    status = run.status
    summary = status
    try:
        if status == WorkflowRun.Status.DONE:
            summary = 'done'
        elif status == WorkflowRun.Status.AWAITING_APPROVAL:
            summary = 'waiting'
        elif status == WorkflowRun.Status.FAILED:
            summary = (run.error or 'failed').strip()[:200] or 'failed'
        elif status == WorkflowRun.Status.HANDLED:
            first_failed = next(
                (nr for nr in run.node_runs.all() if nr.status == NodeRun.Status.FAILED), None
            )
            if first_failed is None:
                summary = 'handled'
            else:
                summary = f'{first_failed.node_id} failed — handled'
    except Exception:
        summary = status
    try:
        ok_count, failed_count, reason = aw._node_tallies(run)
    except Exception:
        ok_count, failed_count, reason = 0, 0, ''
    return {
        'id': run.id,
        'status': status,
        'finished_at': run.completed_at.isoformat() if run.completed_at else None,
        'summary': summary,
        'reason': reason,
        'ok_count': ok_count,
        'failed_count': failed_count,
    }
