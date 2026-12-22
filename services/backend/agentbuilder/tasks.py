"""Celery tasks that make workflow triggers FIRE (not just be configured).

`tick_workflow_schedules` runs every minute (registered as a django-celery-beat
PeriodicTask in migration 0007). It scans active workflows whose trigger node is a
cron trigger and dispatches the due ones to `run_workflow_task`, which executes the
graph via the same `run_definition` path the "Test run" button uses.

Time-of-day comparisons use the server's local time (`timezone.localtime`). A
`last_scheduled_at` stamp gives the once-per-window guard; the first time the
scheduler sees an active workflow it just starts the clock (no immediate fire).
"""

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from core import background

from .models import WorkflowDefinition

# Lifted out (2026-08-22 file-size paydown) and re-exported: `agentbuilder.tasks.<name>` is the
# ONE address callers and test patches use. Carve-out: `expire_launch_callback` resolves
# `_on_failure` in tasks_launch's OWN globals, so patch `agentbuilder.tasks_launch._on_failure`.
from .tasks_cron import _DOW, _cron_cfg, _is_due, _parse_time  # noqa: F401
from .tasks_launch import (  # noqa: F401
    _failure_of,
    _on_failure,
    expire_launch_callback,
)

# How long a workflow may stay parked on a coding run before the reaper fails it
# loudly. Runs normally take minutes-to-tens-of-minutes; 2h covers queue wait.
LAUNCH_CALLBACK_TTL_HOURS = 2


@shared_task
def run_workflow_task(definition_id, trigger_payload=None):
    """Execute one workflow off the beat thread (slow: DB/LLM/GitHub)."""
    from .run_builder import run_definition

    d = WorkflowDefinition.objects.filter(id=definition_id, is_active=True).first()
    if not d:
        return 'skipped (inactive/missing)'
    run = run_definition(
        d, owner=d.owner, project=d.project, trigger_payload=trigger_payload or {'via': 'schedule'}
    )
    return f'run {run.id} -> {run.status}'


@shared_task
def tick_workflow_schedules():
    """Every minute: fire each active cron workflow that's due."""
    now = timezone.localtime()
    fired = 0
    for d in WorkflowDefinition.objects.filter(is_active=True):
        try:
            cfg = _cron_cfg(d)
            if not cfg:
                continue
            if d.last_scheduled_at is None:  # first sight — start the clock, don't fire
                d.last_scheduled_at = now
                d.save(update_fields=['last_scheduled_at'])
                continue
            if _is_due(cfg, timezone.localtime(d.last_scheduled_at), now):
                d.last_scheduled_at = now
                d.save(update_fields=['last_scheduled_at'])
                background.submit(run_workflow_task, d.id, {'via': 'schedule'})
                fired += 1
        except Exception:  # one bad workflow must not stall the whole tick
            continue
    return f'fired {fired}'


@shared_task
def resume_workflow_from_run(run_id):
    """Resume workflows parked on a coding Run that just flipped terminal.

    The second caller of the resume path (the first is human gate approval).
    Enqueued by devtools.complete_job AFTER the completion write commits — fire-and-
    forget, so a bad workflow node can never wedge the runner's completion path.

    Idempotency: each WorkflowRunCallback is claimed with an atomic pending→fired
    UPDATE. Two jobs of one Run racing all_terminal can both enqueue this task; only
    one claim wins, so the workflow resumes (and any downstream side effect fires)
    exactly once. A run that failed still resumes — the launch_run node's outputs
    carry run_status='failed' with a blank pr_url, so the workflow sees the outcome
    instead of parking forever.
    """
    from devtools.models import Run, RunJob

    from . import exec_launch
    from .models import NodeRun, WorkflowRun, WorkflowRunCallback
    from .run_builder import _registry
    from .workflow.executor import run_workflow

    run = Run.objects.filter(id=run_id).first()
    if run is None or run.status not in (Run.Status.DONE, Run.Status.FAILED):
        return f'run {run_id} missing or not terminal — skipped'

    ticket_ids = list(RunJob.objects.filter(run=run).values_list('ticket_id', flat=True))
    resumed = 0
    for cb in WorkflowRunCallback.objects.filter(
        ticket_id__in=ticket_ids, state=WorkflowRunCallback.State.PENDING
    ):
        claimed = WorkflowRunCallback.objects.filter(
            id=cb.id,
            state=WorkflowRunCallback.State.PENDING,
        ).update(state=WorkflowRunCallback.State.FIRED, fired_at=timezone.now())
        if not claimed:  # another worker won the race
            continue
        try:
            wf_run = cb.workflow_run
            if wf_run.status != WorkflowRun.Status.AWAITING_APPROVAL:
                continue  # settled some other way (e.g. failed) — nothing to resume
            node_run = wf_run.node_runs.filter(
                node_id=cb.node_id, status=NodeRun.Status.AWAITING_APPROVAL
            ).first()
            if node_run is None:
                continue
            ticket = cb.ticket
            waiting, delivered = exec_launch.wait_outcome(cb, run, ticket)
            if waiting:
                continue  # another ticket of this node is still in flight — stay parked
            failed, kind, message = _failure_of(run, cb, ticket)
            if (
                failed
                # ONLY THE ARTIFACT CHECK, never a Run that actually failed. `_failure_of`
                # classifies a FAILED Run as `run.error_kind or 'agent'`, and `error_kind`
                # is a free CharField carrying whatever the runner sent — the runner emits
                # the literal 'delivery' for a failed `git push` (runner/delivery.py:129)
                # and for "PR delivery produced no PR" (:206). Matching on the kind alone
                # therefore cleared a run whose code never reached the remote, and the node
                # went DONE on a SIBLING's pr_url. runner/delivery.py:125 records this same
                # class being fixed once inside the runner; this is it one layer up, so the
                # status is checked here rather than trusting a string the runner owns.
                and run.status != Run.Status.FAILED
                and kind == 'delivery'
                and delivered['pr_url']
            ):
                # One stream, one branch, ONE reused pull request: whichever Run opened it
                # delivered for every ticket of this node, so the batch that reused the
                # branch reporting no pr_url of its own is not a delivery failure.
                failed, kind, message = False, '', ''
            if not failed:
                # THE NODE'S OWN TRANSITION IS THE EXACTLY-ONCE LOCK, not the callback
                # claim: two Runs of one node can flip terminal in the same instant and
                # each claim its own callback, and only one of them may resume the graph.
                claimed_node = NodeRun.objects.filter(
                    id=node_run.id, status=NodeRun.Status.AWAITING_APPROVAL
                ).update(
                    outputs={
                        **(node_run.outputs or {}),  # park-time proposals, for the timeline
                        **delivered,
                        'run_status': run.status,
                        'ticket_id': ticket.id,
                    },
                    status=NodeRun.Status.DONE,
                    completed_at=timezone.now(),
                )
                if not claimed_node:  # a sibling callback un-parked the node first
                    continue
                run_workflow(resume=wf_run, node_registry=_registry(wf_run.project))
                resumed += 1
                continue
            # The coding run failed (or delivered nothing). Honest status: the node
            # is FAILED either way; on_failure decides whether the failure routes
            # (resume → the 'failure' branch runs → run terminates 'handled') or
            # stops the run (WorkflowRun FAILED, no resume).
            claimed_node = NodeRun.objects.filter(
                id=node_run.id, status=NodeRun.Status.AWAITING_APPROVAL
            ).update(
                outputs={
                    **(node_run.outputs or {}),
                    'pr_url': run.pr_url or '',
                    'run_status': run.status,
                    'ticket_id': ticket.id,
                    'error': {
                        'kind': kind,
                        'message': message,
                        'node': cb.node_id,
                        'ticket_id': ticket.id,
                    },
                    'branch': 'failure',  # routing key — only 'failure'-labeled edges follow
                },
                status=NodeRun.Status.FAILED,
                error=message,
                completed_at=timezone.now(),
            )
            if not claimed_node:  # a sibling callback settled the node first
                continue
            if _on_failure(wf_run, cb.node_id) == 'continue':
                run_workflow(resume=wf_run, node_registry=_registry(wf_run.project))
            else:
                wf_run.status = WorkflowRun.Status.FAILED
                wf_run.error = message
                wf_run.completed_at = timezone.now()
                wf_run.save(update_fields=['status', 'error', 'completed_at'])
            resumed += 1
        except Exception as exc:
            # The callback is already FIRED — if we bailed silently the workflow would
            # park forever with nothing left to un-park it. Fail it loudly instead;
            # one bad workflow must not block the other callbacks. RUNNING is included
            # because run_workflow(resume=…) flips the run to RUNNING before executing —
            # a crash mid-resume would otherwise wedge the run as RUNNING forever.
            WorkflowRun.objects.filter(
                id=cb.workflow_run_id,
                status__in=(WorkflowRun.Status.AWAITING_APPROVAL, WorkflowRun.Status.RUNNING),
            ).update(
                status=WorkflowRun.Status.FAILED,
                completed_at=timezone.now(),
                error=f'resume after coding run {run_id} crashed: {exc}',
            )
            continue
    return f'resumed {resumed} workflow(s) for run {run_id}'


@shared_task
def reap_stale_launch_callbacks():
    """Every 10 min (beat, migration 0009): fail workflows parked on a coding run
    that never reported back within LAUNCH_CALLBACK_TTL_HOURS.

    Human gates may wait forever by design; a launch_run park may not — a dead
    runner or a wedged run would otherwise park the workflow for good. Claims each
    callback with the same atomic pending→expired CAS the resume task uses
    (`expire_launch_callback`), so a completion racing the reaper settles exactly
    one way: whoever claims first wins, the loser no-ops.
    """
    from .models import WorkflowRunCallback

    cutoff = timezone.now() - timedelta(hours=LAUNCH_CALLBACK_TTL_HOURS)
    expired = 0
    for cb in WorkflowRunCallback.objects.filter(
        state=WorkflowRunCallback.State.PENDING, created_at__lt=cutoff
    ).select_related('ticket__project'):
        # A CLAIMED ticket runs on the claim's clock, not the callback's. The TTL is
        # measured from created_at, which nothing refreshes — so a claim landing after
        # hour 2 (runner off overnight, claim at hour 3) left the callback already
        # expired-on-arrival, and the next beat killed the workflow seconds into a
        # healthy paid run whose completion then no-opped against the EXPIRED row.
        # ticket.started_at is stamped by both claim endpoints; never-claimed tickets
        # (started_at NULL) keep the plain created_at TTL.
        if (
            cb.ticket.status != 'queued'
            and cb.ticket.started_at is not None
            and cb.ticket.started_at > cutoff
        ):
            continue
        msg = (
            f'coding run for ticket {cb.ticket_id} did not report back within '
            f'{LAUNCH_CALLBACK_TTL_HOURS}h — check the ticket/run in varic'
        )
        if expire_launch_callback(cb, msg):
            expired += 1
    return f'expired {expired} launch callback(s)'
