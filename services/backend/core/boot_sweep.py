"""What the desktop server settles at boot, before it serves anything: the work the last
process died holding.

Background work on the desktop profile runs on threads of the one server process
(`core/background.py`), and the app SIGKILLs that process five seconds after asking it to
quit. So at every boot there may be `core.BackgroundJob` rows still `queued` or `running`
and workflow runs still `running`, none of which anything is working on. Mid-flight that
question is a race; at boot it has an answer, because `server.lock` allows one server per
data folder: a row carrying another `boot_id` belongs to a process that is gone.

CALLED IN EXACTLY ONE PLACE: `config/gunicorn_desktop.py`'s `post_worker_init`, before
the scheduler starts. `run()` and `fail_interrupted_runs()` both raise under any backend
but `threads`. On hosted a workflow runs in a celery worker while the web process restarts
on its own, so "this process booted" says nothing about that run, and this sweep would
fail live ones.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_boot_sweep
"""

import logging

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from . import background
from .models import BackgroundJob

log = logging.getLogger('varic.boot_sweep')

# The orchestrator's sentence (`orchestrator/workflow_recovery.py`), word for word: it is
# what the run panel has always shown for this on the desktop.
INTERRUPTED_RUN_ERROR = 'Interrupted by an app restart — the run did not finish. Run it again.'

# A job that has been started this many times is not started again. Whatever keeps killing
# the process mid-job may be the job, and re-driving it at every boot would be an app that
# never stays up.
MAX_ATTEMPTS = 3

REDRIVE, FAIL = 'redrive', 'fail'

# task -> (still `queued`, was `running`). The reason is the task's own body, read
# 2026-10-05; re-read it before changing a row.
POLICY = {
    # Its first act is to create the WorkflowRun, so `queued` means nothing has happened:
    # run it. `running` means nodes may have spent model calls, posted a PR review or
    # queued tickets, and nothing in the task is idempotent against a second pass. The
    # WorkflowRun it left behind is failed by `fail_interrupted_runs`.
    'agentbuilder.tasks.run_workflow_task': (REDRIVE, FAIL),
    # Every step is a conditional UPDATE (callback pending→fired, then the node's own
    # awaiting→done/failed), so a second pass redoes nothing already settled. A pass that
    # died between those two UPDATEs left a callback `fired` that nothing will ever act
    # on: `_reopen_callbacks` puts it back to `pending` first, or the parked workflow
    # waits out the 2h reaper for a coding run that finished long ago.
    'agentbuilder.tasks.resume_workflow_from_run': (REDRIVE, REDRIVE),
    # These three answer a Slack click or mention. Slack reaches a public URL, which the
    # desktop does not have, so nothing submits them here. If one ever did: the reply goes
    # to a `response_url` Slack expires, a late approval is one nobody is watching for,
    # and a re-run mention fires its workflow a second time.
    'agentbuilder.tasks.process_slack_interaction': (FAIL, FAIL),
    'agentbuilder.tasks.process_slack_show_details': (FAIL, FAIL),
    'agentbuilder.tasks.process_slack_mention': (FAIL, FAIL),
    # `run_build` starts with a conditional accepted→running claim, so `queued` re-drives
    # safely — and must: the 24h reaper only sees a build that already has its envelope
    # ticket, which a build that never started does not. After the claim a second pass is
    # a no-op by that same claim, so there is nothing to re-drive; the reaper settles it
    # once the ticket exists.
    'devtools.extension.tasks.resolve_extension_build': (REDRIVE, FAIL),
    # Test server: a person is watching it, and its key was wiped or is about to be. A run
    # nobody finished is failed, its row too (`endpoint_checks.sweep`); they press Test again.
    'devtools.tasks.run_endpoint_checks': (FAIL, FAIL),
    # The agent event inbox's wake: idempotent, and the event rows are the truth.
    'devtools.tasks.drain_agent_events': (REDRIVE, REDRIVE),
    # One release: a Slack event an earlier version left as a ledger row lands in the inbox,
    # where its key starts one run at most.
    'devtools.tasks.agent_slack_mention': (REDRIVE, REDRIVE),
    'devtools.tasks.agent_slack_message': (REDRIVE, REDRIVE),
    # An issue's title: a conditional UPDATE on an empty one, so any pass is safe.
    'devtools.tasks.fetch_issue_title': (REDRIVE, REDRIVE),
    # The pull request comment: the issue row is stamped after the tracker took it, so a pass
    # that died in between may have commented already. Said once beats said twice.
    'devtools.tasks.issue_writeback': (REDRIVE, FAIL),
}
# A task this table does not name: never run something twice on a guess.
UNKNOWN = (FAIL, FAIL)


def decide(task: str, state: str, attempts: int) -> tuple[str, str]:
    """`(action, error)` for one row another boot left behind. Pure."""
    queued, running = POLICY.get(task, UNKNOWN)
    was_running = state == BackgroundJob.State.RUNNING
    action = running if was_running else queued
    if action == REDRIVE and attempts >= MAX_ATTEMPTS:
        return FAIL, f'Interrupted by an app restart {attempts} times without finishing.'
    if action == REDRIVE:
        return REDRIVE, ''
    if task not in POLICY:
        return FAIL, 'Interrupted by an app restart. Not run again: no recovery rule for it.'
    if was_running:
        return FAIL, 'Interrupted by an app restart while running. Not run again.'
    return FAIL, 'Interrupted by an app restart before it started. Not run.'


def _require_desktop(what):
    if settings.BACKGROUND_BACKEND != 'threads':
        raise ImproperlyConfigured(
            f'core.boot_sweep.{what} is the desktop profile only (BACKGROUND_BACKEND='
            f'{settings.BACKGROUND_BACKEND!r}); on hosted it would fail live celery runs.'
        )


def fail_interrupted_runs(now) -> int:
    """Fail every workflow run still `running`, and its `running` steps. Returns the count.

    `awaiting_approval` is left alone: a parked gate is waiting on a person and a parked
    `launch_run` on the runner, and both are meant to outlive a restart. A step still
    `running` UNDER such a run goes back to `pending`: nothing in this process is running
    it. That row is a wave sibling whose result was dropped when the gate beside it parked
    the run (`workflow/waves.py`), and the resume runs the step again. `failed` and
    `skipped` are both wrong for it: the resume reads either as settled
    (`workflow/resume.py::_TERMINAL`), would not run the step, and would hand what follows
    an empty result."""
    _require_desktop('fail_interrupted_runs')
    from agentbuilder.models import NodeRun, WorkflowRun

    settled = {'error': INTERRUPTED_RUN_ERROR, 'completed_at': now, 'updated_at': now}
    with transaction.atomic():
        NodeRun.objects.filter(
            run__status=WorkflowRun.Status.AWAITING_APPROVAL, status=NodeRun.Status.RUNNING
        ).update(status=NodeRun.Status.PENDING, updated_at=now)
        ids = list(
            WorkflowRun.objects.filter(status=WorkflowRun.Status.RUNNING).values_list(
                'id', flat=True
            )
        )
        if not ids:
            return 0
        WorkflowRun.objects.filter(id__in=ids).update(status=WorkflowRun.Status.FAILED, **settled)
        # The step that was mid-flight settles too, or the run reads failed while its own
        # node keeps spinning in the panel.
        NodeRun.objects.filter(run_id__in=ids, status=NodeRun.Status.RUNNING).update(
            status=NodeRun.Status.FAILED, **settled
        )
    log.info('workflows: failed %d run(s) interrupted by a restart', len(ids))
    return len(ids)


def _reopen_callbacks(job) -> None:
    """Before re-driving a `resume_workflow_from_run` that died mid-pass: every callback of
    that coding run it had claimed (`fired`) whose node is still parked goes back to
    `pending`, so the re-driven pass can claim it again."""
    from agentbuilder.models import NodeRun, WorkflowRun, WorkflowRunCallback
    from devtools.models import RunJob

    tickets = list(RunJob.objects.filter(run_id=job.args[0]).values_list('ticket_id', flat=True))
    for cb in WorkflowRunCallback.objects.filter(
        ticket_id__in=tickets, state=WorkflowRunCallback.State.FIRED
    ).select_related('workflow_run'):
        parked = (
            cb.workflow_run.status == WorkflowRun.Status.AWAITING_APPROVAL
            and NodeRun.objects.filter(
                run_id=cb.workflow_run_id,
                node_id=cb.node_id,
                status=NodeRun.Status.AWAITING_APPROVAL,
            ).exists()
        )
        if parked:
            WorkflowRunCallback.objects.filter(
                pk=cb.pk, state=WorkflowRunCallback.State.FIRED
            ).update(state=WorkflowRunCallback.State.PENDING, fired_at=None)


_BEFORE_REDRIVE = {'agentbuilder.tasks.resume_workflow_from_run': _reopen_callbacks}


def run(now=None, tasks=None) -> dict:
    """Settle everything another boot left behind. `tasks` is the task registry (name ->
    task); the celery app's by default. Returns the counts it logs."""
    _require_desktop('run')
    now = now or timezone.now()
    mine = background.boot_id()
    counts = {'runs_failed': fail_interrupted_runs(now), 'redriven': 0, 'failed': 0}
    # Workflow runs first, and the whole list read before anything is re-driven: a
    # re-driven job starts at once and must not be swept as the last boot's.
    left = list(
        BackgroundJob.objects.filter(
            state__in=(BackgroundJob.State.QUEUED, BackgroundJob.State.RUNNING)
        ).exclude(boot_id=mine)
    )
    if left and tasks is None:
        from . import scheduler

        tasks = scheduler.registry()
    for job in left:
        try:
            action, error = decide(job.task, job.state, job.attempts)
            task = tasks.get(job.task) if action == REDRIVE else None
            if action == REDRIVE and task is None:
                action, error = FAIL, 'Interrupted by an app restart. Its task no longer exists.'
            if action == FAIL:
                BackgroundJob.objects.filter(pk=job.pk).update(
                    state=BackgroundJob.State.FAILED, error=error, finished_at=now, updated_at=now
                )
                counts['failed'] += 1
                continue
            if job.state == BackgroundJob.State.RUNNING and job.task in _BEFORE_REDRIVE:
                _BEFORE_REDRIVE[job.task](job)
            BackgroundJob.objects.filter(pk=job.pk).update(
                state=BackgroundJob.State.QUEUED, boot_id=mine, updated_at=now
            )
            background.enqueue(job.pk, task, job.args, job.kwargs)
            counts['redriven'] += 1
        except Exception as exc:
            # One row that cannot be re-driven (arguments its task cannot take, say) must
            # not leave the rest unsettled, and must not stay `queued` or `running` itself:
            # the next boot would find it again, and every boot after that.
            log.exception('boot sweep: job %s (%s) could not be re-driven', job.pk, job.task)
            BackgroundJob.objects.filter(pk=job.pk).exclude(boot_id=mine).update(
                state=BackgroundJob.State.FAILED,
                error=(
                    'Interrupted by an app restart. Could not be run again: '
                    f'{type(exc).__name__}: {exc}'
                )[: background.ERROR_CHARS],
                finished_at=now,
                updated_at=now,
            )
            counts['failed'] += 1
    counts['pruned'] = background.prune(now)
    try:
        from devtools import endpoint_checks

        counts['check_runs_failed'] = endpoint_checks.sweep(now)
    except Exception:
        log.exception('boot sweep: could not settle the Test server runs left running')
    try:
        from devtools import local_box

        released = local_box.release_abandoned_work(now)
        if any(released.values()):
            log.info(
                'boot %s: released %d ticket job(s) and %d rulebook scan(s) whose runner is '
                'gone, and ended %d setup run(s) the box agent held',
                mine,
                released['jobs'],
                released['scans'],
                released['setups'],
            )
    except Exception:
        log.exception('boot sweep: could not release the work a dead runner held')
    log.info(
        'boot %s: %d workflow run(s) failed as interrupted; background jobs: %d re-driven, '
        '%d failed, %d old row(s) deleted',
        mine,
        counts['runs_failed'],
        counts['redriven'],
        counts['failed'],
        counts['pruned'],
    )
    return counts
