"""Stop: how a running step hears that its run was stopped, and how a stopped run ends.

The stop endpoint can only write the run's status, from another request. The walk reads
it at every step boundary (`cancel_requested`); a step in the middle of a model call hears
it through `heard`, which sets the Stop the model layer listens for
(`llm_core.vendor_tools.stop_on`), so the call hangs up instead of running to its answer.
"""

import logging
import threading
from contextlib import contextmanager

from django.db import DatabaseError, connections
from django.utils import timezone

from agentbuilder import metrics
from agentbuilder.models import NodeRun, WorkflowRun
from llm_core import vendor_tools

log = logging.getLogger(__name__)

#: How often a running step looks for its run's stop.
POLL_S = 1.0
#: The outputs of a step the stop found running: it began, and was not let finish.
STOPPED_MID_STEP = {'stopped': True}


def cancel_requested(run: WorkflowRun) -> bool:
    """The cancel endpoint flips the run's status from another request/worker —
    always RE-READ from the DB, never trust the in-memory instance."""
    return (
        WorkflowRun.objects.filter(id=run.id).values_list('status', flat=True).first()
    ) == WorkflowRun.Status.CANCELLED


@contextmanager
def heard(run):
    """Model calls made in this block, on this thread or one handed `carried`, hang up
    when the run is stopped. The look is a thread with its own connection, closed with it."""
    stopped, over = threading.Event(), threading.Event()

    def watch():
        try:
            while not over.wait(POLL_S):
                try:
                    if cancel_requested(run):
                        stopped.set()
                        return
                except DatabaseError as exc:
                    log.warning('stop watch could not read run %s (%s)', run.id, exc)
        finally:
            connections.close_all()

    watcher = threading.Thread(target=watch, daemon=True, name='workflow-stop-watch')
    watcher.start()
    try:
        with vendor_tools.stop_on(stopped):
            yield
    finally:
        over.set()
        watcher.join()


def mid_call(exc) -> bool:
    """Whether `exc` is the Stop leaving a model call, however a step re-raised it."""
    while exc is not None:
        if isinstance(exc, vendor_tools.StreamStopped):
            return True
        exc = exc.__cause__
    return False


def finish_cancelled(run: WorkflowRun, traces=None) -> WorkflowRun:
    """A stopped run's end: every step still running is SKIPPED (a step has no stopped
    status), marked `STOPPED_MID_STEP` in its outputs, with what it spent kept from
    `traces` ({node_id: trace}); every step with no row gets a SKIPPED one; and the run is
    CANCELLED (terminal + honest, R12 — never presents as succeeded). completed_at is
    kept if the cancel endpoint stamped it."""
    spec = run.spec or {}
    for row in run.node_runs.filter(status=NodeRun.Status.RUNNING):
        metrics.settle(row, (traces or {}).get(row.node_id) or row.trace)
        row.status = NodeRun.Status.SKIPPED
        row.outputs = dict(STOPPED_MID_STEP)
        row.completed_at = timezone.now()
        row.save()
    existing = set(run.node_runs.values_list('node_id', flat=True))
    for n in spec.get('nodes', []):
        if n['id'] not in existing:
            NodeRun.objects.create(
                run=run,
                node_id=n['id'],
                node_type=n['type'],
                status=NodeRun.Status.SKIPPED,
                completed_at=timezone.now(),
            )
    run.status = WorkflowRun.Status.CANCELLED
    if run.completed_at is None:
        run.completed_at = timezone.now()
    run.save(update_fields=['status', 'completed_at'])
    return run
