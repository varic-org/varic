"""Stopping a ticket that is running, and settling a run nothing is working on.

A STOP IS A REQUEST. The runner owns the model CLI, so the control plane only marks the
job (`RunJob.cancel_requested`); the runner asks which of its jobs to stop
(`GET /runner/jobs/stop-requests/`), ends that ticket's process tree and reports the job
`failed` / `stopped`, and the ticket blocked with "Stopped by you". Until that report the
ticket stays `in_progress` and its row says `stop_requested`. A job claimed by a runner
that did not advertise `stop` is settled here at once: nothing would ever report it.

A stopped ticket ends BLOCKED, never queued: Reset puts it back to ready. A lease that runs
out on a job somebody asked to stop (the runner died first, the app was quit) is settled
the same way instead of being requeued (`tasks/runs._requeue_expired`).

A RUN WITH NO JOB is a run whose ticket was deleted: the job row cascades with the ticket.
It is settled `failed` / `cancelled`, at the delete, on the reaper's round and at the
desktop's boot.
"""

from django.db.models import Exists, OuterRef

from .models import DevToolsTicket, Run, RunJob

STOPPED = 'stopped'
CANCELLED = 'cancelled'
STOPPED_MESSAGE = 'Stopped by you.'
OLD_RUNNER_MESSAGE = (
    'Stopped by you. An older runner was working on it and could not be interrupted, so '
    'it may keep going until its current step ends; nothing more it does is recorded.'
)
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


def request_stop(ticket, now) -> bool:
    """Stop `ticket`. False when it is neither queued nor running."""
    if ticket.status == 'queued':
        DevToolsTicket.objects.filter(id=ticket.id, status='queued').update(
            status='ready', updated_at=now
        )
        return True
    if ticket.status != 'in_progress':
        return False
    jobs = list(RunJob.objects.filter(ticket=ticket, status=RunJob.Status.RUNNING))
    for job in jobs:
        if job.can_stop:
            RunJob.objects.filter(id=job.id, status=RunJob.Status.RUNNING).update(
                cancel_requested=True, updated_at=now
            )
        else:
            settle(job, now, OLD_RUNNER_MESSAGE)
    if not jobs:
        # Marked running with nothing running it: there is no runner to wait for.
        DevToolsTicket.objects.filter(id=ticket.id, status='in_progress').update(
            status='blocked', last_run_note=note(STOPPED_MESSAGE), updated_at=now
        )
    return True


def stop_requested(ticket) -> bool:
    """A stop was asked for and the runner has not reported yet."""
    return (
        ticket.status == 'in_progress'
        and RunJob.objects.filter(
            ticket_id=ticket.id, status=RunJob.Status.RUNNING, cancel_requested=True
        ).exists()
    )


def delete_ticket(ticket, now) -> None:
    """Delete a ticket and end every run it leaves with no job. The runner hears of it
    from `stop-requests`, where a job that no longer exists is a job to stop."""
    run_ids = set(
        RunJob.objects.filter(ticket=ticket, status__in=_LIVE_JOBS)
        .exclude(run_id=None)
        .values_list('run_id', flat=True)
    )
    ticket.delete()
    for run_id in run_ids:
        end_run_if_idle(run_id, now, CANCELLED, TICKET_DELETED)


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
