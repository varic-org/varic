"""How a workflow parked on a coding run reads that run's outcome — and expires it.

Lifted verbatim out of `tasks.py` (2026-08-22 file-size paydown; the expiry body
followed 2026-08-29). A LEAF — every body imports what it needs locally, so this
module imports nothing at the top and cannot cycle. `resume_workflow_from_run` and
`reap_stale_launch_callbacks` read these names as `tasks.py` globals via the
re-export.
"""


def _on_failure(wf_run, node_id):
    """How the parked node wants its failure handled: 'continue' or 'stop' (default).
    Read from the run's spec snapshot (the engine-level node config) — no extra column."""
    for n in (wf_run.spec or {}).get('nodes', []):
        if n.get('id') == node_id:
            return ((n.get('config') or {}).get('on_failure')) or 'stop'
    return 'stop'


def _failure_of(run, cb, ticket):
    """Classify a terminal coding Run as (failed, kind, message); (False, '', '') if fine."""
    from devtools.models import Run

    if run.status == Run.Status.FAILED:
        return (
            True,
            run.error_kind or 'agent',
            run.error_message or f'coding run failed — ticket {ticket.id} blocked',
        )
    # Artifact check: the runner should never report DONE without a PR in pr mode,
    # but the engine must not trust it — a blank pr_url would silently break every
    # downstream {{ node.pr_url }} binding.
    if cb.delivery_mode == 'pr' and not (run.pr_url or '').strip():
        return True, 'delivery', 'coding run finished but no PR was produced'
    return False, '', ''


def _defers_to_extension_reaper(cb) -> bool:
    """A still-queued `EXT-` envelope on a local-execution project is waiting on the
    CUSTOMER'S runner, which may legitimately be off for hours — the 24h extension
    reaper (devtools.tasks.extension.reap_stale_extension_builds) owns that wait and
    expires this callback itself when it fires. ONLY where that backstop actually
    exists may this reaper defer: an EXT envelope, on a local project, whose
    ExtensionBuild row is still there — the 24h reaper finds builds BY that row, so a
    ticket whose row was deleted (admin cleanup) is invisible to it, and deferring on
    the id prefix alone would leave the callback pending forever."""
    if not str(cb.ticket_id).startswith('EXT-'):
        return False
    ticket = cb.ticket
    if (
        ticket.status != 'queued'
        or ticket.project.execution_mode != ticket.project.ExecutionMode.LOCAL
    ):
        return False
    from devtools.models import ExtensionBuild

    return ExtensionBuild.objects.filter(
        project_id=ticket.project_id, build_id=str(cb.ticket_id)[len('EXT-') :]
    ).exists()


def expire_launch_callback(cb, msg: str) -> bool:
    """Claim one PENDING callback (the atomic pending→expired CAS the resume task also
    uses) and route the parked workflow's failure; False when a resume claimed it
    first — its win. Lifted verbatim from `reap_stale_launch_callbacks`' loop body so
    the 24h extension reaper expires a deferred callback through exactly the machinery
    the 2h reaper uses, rather than a second implementation of it."""
    from django.utils import timezone

    from .models import NodeRun, WorkflowRun, WorkflowRunCallback
    from .run_builder import _registry
    from .workflow.executor import run_workflow

    claimed = WorkflowRunCallback.objects.filter(
        id=cb.id,
        state=WorkflowRunCallback.State.PENDING,
    ).update(state=WorkflowRunCallback.State.EXPIRED, fired_at=timezone.now())
    if not claimed:  # a resume claimed it in the meantime — its win
        return False
    now = timezone.now()
    wf_run = cb.workflow_run
    node_run = NodeRun.objects.filter(
        run_id=cb.workflow_run_id, node_id=cb.node_id, status=NodeRun.Status.AWAITING_APPROVAL
    ).first()
    if (
        node_run is not None
        and _on_failure(wf_run, cb.node_id) == 'continue'
        and wf_run.status == WorkflowRun.Status.AWAITING_APPROVAL
    ):
        # The node handles its own failure — route the 'failure' branch instead
        # of failing the whole run (kind='timeout' so downstream can tell).
        node_run.outputs = {
            **(node_run.outputs or {}),
            'ticket_id': cb.ticket_id,
            'error': {
                'kind': 'timeout',
                'message': msg,
                'node': cb.node_id,
                'ticket_id': cb.ticket_id,
            },
            'branch': 'failure',
        }
        node_run.status = NodeRun.Status.FAILED
        node_run.error = msg
        node_run.completed_at = now
        node_run.save(update_fields=['outputs', 'status', 'error', 'completed_at'])
        try:
            run_workflow(resume=wf_run, node_registry=_registry(wf_run.project))
        except Exception as exc:  # same loud-failure rule as the resume task
            # RUNNING included for the same reason as the resume task's handler:
            # run_workflow(resume=…) flips to RUNNING before executing.
            WorkflowRun.objects.filter(
                id=cb.workflow_run_id,
                status__in=(WorkflowRun.Status.AWAITING_APPROVAL, WorkflowRun.Status.RUNNING),
            ).update(
                status=WorkflowRun.Status.FAILED,
                completed_at=timezone.now(),
                error=f'resume after launch timeout crashed: {exc}',
            )
    # ONLY THE RUN THIS CALLBACK IS STILL PARKING: the node CAS is what says so, so the
    # WorkflowRun is failed only when this expiry is what un-parked it. One
    # `await_tickets` node holds MANY callbacks and a never-fired leftover is normal —
    # failing on `id` + AWAITING_APPROVAL alone killed runs that had moved on to
    # another node and were parked on a perfectly healthy coding run.
    elif NodeRun.objects.filter(
        run_id=cb.workflow_run_id,
        node_id=cb.node_id,
        status=NodeRun.Status.AWAITING_APPROVAL,
    ).update(status=NodeRun.Status.FAILED, error=msg, completed_at=now):
        WorkflowRun.objects.filter(
            id=cb.workflow_run_id,
            status=WorkflowRun.Status.AWAITING_APPROVAL,
        ).update(status=WorkflowRun.Status.FAILED, error=msg, completed_at=now)
    return True
