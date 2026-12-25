"""Opening a run segment: a fresh WorkflowRun, or a parked one put back to RUNNING.

Resume is what the durable NodeRun (Seam 1) buys: a run that paused at a gate comes
back with its context rebuilt from the NodeRuns that already finished, so no upstream
node re-executes. Both entry paths land on the same shape — (run, nodes, edges,
context) — which is why `run_workflow` can be written once instead of twice.

The graph itself comes back from the run's own `spec` snapshot on resume, never from
the caller: a definition edited while the run was parked must not change the graph
mid-flight.
"""

from django.utils import timezone

from agentbuilder.models import NodeRun, WorkflowRun

# NodeRun statuses that mean "this node is finished, don't run it again on resume".
# FAILED is included so a failed-and-continued node (on_failure='continue') keeps its
# error outputs in the rebuilt context and replays its 'failure' branch on resume.
# (Runs that _fail_run'd are status=failed and never resumed, so this is safe.)
_TERMINAL = {NodeRun.Status.DONE, NodeRun.Status.SKIPPED, NodeRun.Status.FAILED}


def _context_from_done_nodes(run: WorkflowRun) -> dict:
    """Rebuild the binding context for a resume from the run's finished NodeRuns."""
    context: dict = {'trigger': run.trigger_payload or {}}
    for nr in run.node_runs.filter(status__in=list(_TERMINAL)):
        context[nr.node_id] = nr.outputs or {}
    return context


def open_run(*, resume, owner, project, definition, nodes, edges, trigger_payload, started_by=None):
    """Return (run, nodes, edges, context) ready for the graph walk.

    `nodes` comes back None when a RESUME lost a race — a cancel landed after the
    caller's status guard — and the caller must return the (already refreshed) run
    without executing anything.
    """
    if resume is None:
        trigger_payload = dict(trigger_payload or {})
        run = WorkflowRun.objects.create(
            owner=owner,
            started_by=started_by,
            project=project,
            definition=definition,
            spec={'nodes': list(nodes or []), 'edges': list(edges or [])},
            trigger_payload=trigger_payload,
            status=WorkflowRun.Status.RUNNING,
            started_at=timezone.now(),
        )
        return run, nodes, edges, {'trigger': trigger_payload}

    run = resume
    spec = run.spec or {}
    context = _context_from_done_nodes(run)
    # Conditional resume: only a still-parked run may go back to RUNNING. A
    # cancel that landed after the caller's status guard must win here — an
    # unconditional write would revert CANCELLED to RUNNING and execute nodes
    # the user was already told did not run (R12/R87).
    resumed = WorkflowRun.objects.filter(
        id=run.id, status=WorkflowRun.Status.AWAITING_APPROVAL
    ).update(status=WorkflowRun.Status.RUNNING, error='')
    if not resumed:
        run.refresh_from_db()
        return run, None, None, None
    run.status = WorkflowRun.Status.RUNNING
    run.error = ''
    return run, spec.get('nodes', []), spec.get('edges', []), context
