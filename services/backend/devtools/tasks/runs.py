"""The two housekeeping tasks that outlive a single run.

`reap_expired_runs` requeues work whose lease expired because the executor died or the
laptop slept; `purge_deleted_projects` finishes the two-stage soft delete — revoke the
secrets as soon as the units report gone, then drop the row once the grace period is
up. Both stay on the DEFAULT queue.

Re-exported from `tasks`; reaches back through `tasks_ns.tasks`.
"""

import subprocess

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .ns import tasks

# How many times a ticket may be attempted before the reaper stops requeueing it and
# parks it 'ready', loudly. RunJob rows per ticket ARE the attempt count — each claim
# mints one — so the cap needs no migration. 3 is a maintainer-adjustable judgment call:
# enough to absorb a slept laptop and a flaky lease, small enough that a wedged ticket
# cannot buy itself a fresh PAID run every ~35 minutes forever (nothing else bounds
# extension spend — api_extension_builds.py says so outright).
MAX_TICKET_ATTEMPTS = 3


def _requeue_expired(job, now) -> bool:
    """Reset one lease-expired job, every write a CONDITIONAL UPDATE.

    The caller's queryset was read once, and each loop iteration can spend ~20s in
    docker cleanup — so a completion landing in that gap must win. A plain save()
    here overwrote DONE with QUEUED off the stale read, and (post-requeue-fix) put a
    FINISHED ticket back to 'queued': the next poll re-ran it — a second paid run
    and a duplicate PR. Returns True when this call actually reset the job.
    """
    from devtools import ticket_stop
    from devtools.models import DevToolsTicket, Run, RunJob

    # Somebody asked for it to stop and the runner never reported (it died, or the app was
    # quit): stopped, not run again.
    if RunJob.objects.filter(
        id=job.id, status=RunJob.Status.RUNNING, lease_expires_at__lt=now, cancel_requested=True
    ).exists():
        return ticket_stop.settle(job, now)

    reset = RunJob.objects.filter(
        id=job.id,
        status=RunJob.Status.RUNNING,
        lease_expires_at__lt=now,
    ).update(status=RunJob.Status.QUEUED, lease_expires_at=None, heartbeat_at=None, updated_at=now)
    if not reset:
        return False  # completed, failed, or heartbeat-renewed since the read — its win

    # Requeue the ticket so the runner ACTUALLY claims it again (both claim endpoints
    # select status='queued' only; the old 'ready' reset parked expired work forever) —
    # but only below the attempt cap. At the cap, park 'ready' and say so.
    attempts = RunJob.objects.filter(ticket_id=job.ticket_id).count()
    if attempts < MAX_TICKET_ATTEMPTS:
        DevToolsTicket.objects.filter(id=job.ticket_id, status='in_progress').update(
            status='queued', updated_at=now
        )
    else:
        parked = DevToolsTicket.objects.filter(id=job.ticket_id, status='in_progress').update(
            status='ready', updated_at=now
        )
        if parked:
            tasks.logger.warning(
                '[devtools] ticket %s hit the retry cap (%s attempts) — parked ready, '
                'not requeued. Something is eating its runs; look before pressing run again.',
                job.ticket_id,
                attempts,
            )

    if job.run_id:
        Run.objects.filter(id=job.run_id, status=Run.Status.RUNNING).update(
            status=Run.Status.QUEUED, updated_at=now
        )
    return True


#: A box that vanished (or whose runner died) mid-ticket: the ticket runs again once, and a
#: second loss stops it. Separate from MAX_TICKET_ATTEMPTS, which stays the fleet's.
BOX_LOSS_LIMIT = 2

BOX_LOST_TWICE = (
    'The worker running this ticket stopped twice while working on it, so it was not tried '
    'again. Check the worker is running, then queue the ticket again.'
)

#: A runner killed for memory would be killed again on the same work: every ticket it was
#: running blocks at once. It may have held several, so no one ticket is named as the cause.
OUT_OF_MEMORY = (
    'The worker ran out of memory while running this ticket{others}{limit}. Give the worker '
    'more memory, then queue it again.'
)


def out_of_memory(limit: str, others: int = 0) -> str:
    return OUT_OF_MEMORY.format(
        others=f' and {others} other{"s" if others > 1 else ""}' if others else '',
        limit=f' (limit {limit})' if limit else '',
    )


def requeue_lost(job, now, *, reason: str, kind: str = 'box_lost') -> bool:
    """End one RUNNING job whose box went away, and put its ticket back -- once.

    Conditional like `_requeue_expired`: a completion that landed after the loss was noticed
    wins, and this returns False without touching it. The job ends `box_lost` rather than
    going back to QUEUED, because RunJob rows ARE the per-ticket attempt record: the ticket's
    own `box_lost` count is what makes the second loss a stop. `kind='oom'` blocks at once,
    with `reason` as the board's note.
    """
    from devtools import api
    from devtools.models import DevToolsTicket, Run, RunJob

    lost = RunJob.objects.filter(id=job.id, status=RunJob.Status.RUNNING).update(
        status=RunJob.Status.FAILED,
        error_kind=kind,
        error_message=reason,
        completed_at=now,
        lease_expires_at=None,
        updated_at=now,
    )
    if not lost:
        return False

    in_progress = DevToolsTicket.objects.filter(id=job.ticket_id, status='in_progress')
    losses = RunJob.objects.filter(ticket_id=job.ticket_id, error_kind='box_lost').count()
    if kind == 'oom':
        in_progress.update(
            status='blocked', last_run_note=api._blocked_note('oom', reason), updated_at=now
        )
    elif losses < BOX_LOSS_LIMIT:
        in_progress.update(status='queued', updated_at=now)
    else:
        in_progress.update(
            status='blocked',
            last_run_note=api._blocked_note('box_lost', BOX_LOST_TWICE),
            updated_at=now,
        )

    # The run holds its lane (and a GLOBAL_CAP slot) while RUNNING, so it must end with its
    # last job or the re-queued ticket can never be claimed.
    if (
        job.run_id
        and not RunJob.objects.filter(
            run_id=job.run_id, status__in=[RunJob.Status.QUEUED, RunJob.Status.RUNNING]
        ).exists()
    ):
        Run.objects.filter(id=job.run_id, status=Run.Status.RUNNING).update(
            status=Run.Status.FAILED,
            completed_at=now,
            error_kind=kind,
            error_message=reason,
            updated_at=now,
        )
    return True


def release_project_jobs(project, reason: str, *, memory_limit: str | None = None) -> int:
    """Every job the project's box runner was holding, released. A box project has one
    runner process, so its RUNNING jobs are exactly what that process took with it.
    `memory_limit` set (even '') = it was killed for memory: each job blocks, `oom`."""
    from devtools import api
    from devtools.models import DevToolsTicket, RunJob

    now = timezone.now()
    jobs = RunJob.objects.filter(project=project, status=RunJob.Status.RUNNING)
    if memory_limit is None:
        return sum(requeue_lost(job, now, reason=reason) for job in jobs)
    alone = out_of_memory(memory_limit)
    ended = [job for job in jobs if requeue_lost(job, now, reason=alone, kind='oom')]
    if len(ended) > 1:
        # Counted from the jobs actually ended: one that completed in the gap is not "another".
        note = out_of_memory(memory_limit, len(ended) - 1)
        RunJob.objects.filter(id__in=[j.id for j in ended]).update(error_message=note)
        DevToolsTicket.objects.filter(id__in=[j.ticket_id for j in ended], status='blocked').update(
            last_run_note=api._blocked_note('oom', note)
        )
    return len(ended)


@shared_task(name='devtools.tasks.reap_expired_runs')
def reap_expired_runs():
    """Requeue runs whose lease has expired (executor died or laptop slept)."""
    from devtools import ticket_stop
    from devtools.models import RunJob

    now = timezone.now()
    ticket_stop.settle_orphan_runs(now)  # a run whose ticket was deleted has no job left
    expired_jobs = RunJob.objects.filter(
        status=RunJob.Status.RUNNING,
        lease_expires_at__lt=now,
    ).select_related('run', 'ticket')

    for job in expired_jobs:
        run_id = job.run_id

        if not _requeue_expired(job, now):
            continue

        # Drop the orphaned per-run database so it doesn't accumulate stale DBs. Only the
        # hosted profile makes one per run; the desktop profile has no compose `db` to ask.
        if run_id and settings.PER_RUN_DATABASES:
            db_name = f'run_{run_id}'
            try:
                subprocess.run(
                    [
                        'docker-compose',
                        'exec',
                        '-T',
                        'db',
                        'psql',
                        '-U',
                        'varic',
                        '-d',
                        'postgres',
                        '-c',
                        f'SELECT pg_terminate_backend(pid) FROM pg_stat_activity '
                        f"WHERE datname = '{db_name}';",
                    ],
                    capture_output=True,
                    timeout=10,
                )
                subprocess.run(
                    [
                        'docker-compose',
                        'exec',
                        '-T',
                        'db',
                        'psql',
                        '-U',
                        'varic',
                        '-d',
                        'postgres',
                        '-c',
                        f'DROP DATABASE IF EXISTS {db_name};',
                    ],
                    capture_output=True,
                    timeout=10,
                )
            except Exception:
                # Best-effort: log but don't raise — the job was already requeued.
                pass

        # Orphaned worktrees in /tmp/varic-worktree-{id} are left for the OS
        # or the next runner start to clean up.  We do not rm -rf arbitrary /tmp
        # paths from a Celery worker for safety.


@shared_task(name='devtools.tasks.purge_deleted_projects')
def purge_deleted_projects():
    """Two-stage cleanup behind the soft delete (2026-08-13).

    `delete_project` marks the project and asks its active box units to stop; it waits for
    nothing. This task finishes the job, and the split into two stages is the whole point:

    **Stage 1 — revoke, as soon as no box unit is RUNNING for the project.** Credentials, runner
    tokens and integration connections (Slack/GitHub/database secrets) are destroyed here,
    NOT at purge time. A 30-day recovery window must not mean a
    30-day-old live GitHub token sitting in a project the user believes is gone. The order also
    matters in the other direction: revoking BEFORE the unit stops makes the still-running
    runner fail credential fetch with 401 mid-ticket. So: ask it to stop, observe, then revoke.
    Restoring a project after this stage means re-entering credentials, which is the correct
    trade for not holding secrets.

    **Stage 2 — hard delete, after the grace period.** CASCADE then takes tickets, runs,
    sessions, conversations and host work. A project with a RUNNING unit is NEVER purged,
    however old: deleting the row would take the unit's cancel flag with it and leave the box
    running work for a project that no longer exists. It is logged and left for the next pass
    instead — refusing beats orphaning.
    """
    from agentbuilder.models import Connection
    from devtools.models import HostWork, Project, ProjectCredential, RunnerToken

    now = timezone.now()
    cutoff = now - timezone.timedelta(days=settings.PROJECT_PURGE_GRACE_DAYS)
    deleted = Project.objects.filter(deleted_at__isnull=False)

    revoked = purged = blocked = 0
    for project in deleted:
        running = list(
            HostWork.objects.filter(project=project, state=HostWork.State.RUNNING).values_list(
                'id', flat=True
            )
        )

        # Stage 1: no box unit is running for it (or there never was one).
        if not running:
            creds = ProjectCredential.objects.filter(project=project).delete()[0]
            tokens = RunnerToken.objects.filter(project=project).delete()[0]
            # Integration connections hold secrets too — a Slack bot token, a GitHub
            # token, database passwords (Connection.secret_config, Fernet at rest) —
            # and were the one secret store this stage forgot. They used to survive
            # the whole grace window on CASCADE alone, which is precisely the
            # "30-day-old live token in a project the user believes is gone" that the
            # docstring above forbids. Deleting them here also releases the Slack
            # workspace binding that was blocking the owner's next install (2026-09-02).
            conns = Connection.objects.filter(project=project).delete()[0]
            if creds or tokens or conns:
                revoked += 1
                tasks.logger.info(
                    '[devtools] project %s (deleted): revoked %s credential(s), %s '
                    'runner token(s), %s connection(s) — no box unit running',
                    project.id,
                    creds,
                    tokens,
                    conns,
                )

        # Stage 2: grace period elapsed AND nothing left running on a box.
        if project.deleted_at <= cutoff:
            if running:
                blocked += 1
                tasks.logger.warning(
                    '[devtools] project %s is past its purge window but box unit(s) %s are '
                    'still running — refusing to hard-delete while a box works on it.',
                    project.id,
                    ', '.join(str(i) for i in running),
                )
                continue
            pid = project.id
            # Agents still on it went with it when it was deleted (before the delete asked).
            project.agents.all().delete()
            project.delete()
            purged += 1
            tasks.logger.info(
                '[devtools] project %s purged (grace period elapsed, no live units)', pid
            )

    if revoked or purged or blocked:
        tasks.logger.info(
            '[devtools] purge_deleted_projects: %s revoked, %s purged, %s blocked',
            revoked,
            purged,
            blocked,
        )
    return {'revoked': revoked, 'purged': purged, 'blocked': blocked}
