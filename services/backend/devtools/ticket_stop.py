"""Settling a ticket job that was asked to stop, and a run nothing is working on.

A job marked `RunJob.cancel_requested` is one its runner should stop: the runner asks
which of its jobs to stop (`GET /runner/jobs/stop-requests/`), ends that ticket's process
tree and reports the job `failed` / `stopped`. A lease that runs out on such a job is
settled here instead of being requeued (`tasks/runs._requeue_expired`): the ticket ends
BLOCKED, never queued.

A RUN WITH NO JOB is a run whose ticket was deleted: the job row cascades with the ticket.
It is settled `failed` / `cancelled` on the reaper's round and at the desktop's boot.
"""

from django.db.models import Exists, OuterRef

from .models import DevToolsTicket, Run, RunJob

STOPPED = 'stopped'
CANCELLED = 'cancelled'
STOPPED_MESSAGE = 'Stopped by you.'
TICKET_DELETED = 'Its ticket was deleted.'

_LIVE_JOBS = (RunJob.Status.QUEUED, RunJob.Status.RUNNING)
_LIVE_RUNS = (Run.Status.QUEUED, Run.Status.RUNNING)


#: What the blocked panel offers, in the order it is pressed.
PRESS = ' Reset, then Run, to try again.'


def note(message: str) -> str:
    return f'⚠ {message}'[: 600 - len(PRESS)] + PRESS


def end_run_if_idle(run_id, now, kind: str, message: str) -> bool:
    """End a live run that has no queued or running job left. Conditional: a run that
    already ended keeps its own answer."""
    if not run_id or RunJob.objects.filter(run_id=run_id, status__in=_LIVE_JOBS).exists():
        return False
    return bool(
        Run.objects.filter(id=run_id, status__in=_LIVE_RUNS).update(
            status=Run.Status.FAILED,
            completed_at=now,
            error_kind=kind,
            error_message=message,
            updated_at=now,
        )
    )


def settle(job, now, message: str = STOPPED_MESSAGE) -> bool:
    """End one RUNNING job as stopped, block its ticket with the reason, end its run if
    that was its last job. A completion that landed first wins, and this returns False."""
    ended = RunJob.objects.filter(id=job.id, status=RunJob.Status.RUNNING).update(
        status=RunJob.Status.FAILED,
        error_kind=STOPPED,
        error_message=message,
        completed_at=now,
        lease_expires_at=None,
        updated_at=now,
    )
    if not ended:
        return False
    DevToolsTicket.objects.filter(id=job.ticket_id, status='in_progress').update(
        status='blocked', last_run_note=note(message), updated_at=now
    )
    end_run_if_idle(job.run_id, now, STOPPED, message)
    return True


def stop_requested(ticket) -> bool:
    """A stop was asked for and the runner has not reported yet."""
    return (
        ticket.status == 'in_progress'
        and RunJob.objects.filter(
            ticket_id=ticket.id, status=RunJob.Status.RUNNING, cancel_requested=True
        ).exists()
    )


def settle_orphan_runs(now) -> int:
    """Every queued or running run that has no job at all, ended as cancelled."""
    jobs = RunJob.objects.filter(run_id=OuterRef('pk'))
    return (
        Run.objects.filter(status__in=_LIVE_RUNS)
        .annotate(has_job=Exists(jobs))
        .filter(has_job=False)
        .update(
            status=Run.Status.FAILED,
            completed_at=now,
            error_kind=CANCELLED,
            error_message=TICKET_DELETED,
            updated_at=now,
        )
    )
