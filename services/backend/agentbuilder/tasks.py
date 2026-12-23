"""Celery tasks that make workflow triggers FIRE (not just be configured).

`tick_workflow_schedules` runs every minute (registered as a django-celery-beat
PeriodicTask in migration 0007). It scans active workflows whose trigger node is a
cron trigger and dispatches the due ones to `run_workflow_task`, which executes the
graph via the same `run_definition` path the "Test run" button uses.

Time-of-day comparisons use the server's local time (`timezone.localtime`). A
`last_scheduled_at` stamp gives the once-per-window guard; the first time the
scheduler sees an active workflow it just starts the clock (no immediate fire).
"""

from celery import shared_task
from django.utils import timezone

from core import background

from .models import WorkflowDefinition

# Re-exported: `agentbuilder.tasks.<name>` is the one address callers and test patches use.
from .tasks_cron import _DOW, _cron_cfg, _is_due, _parse_time  # noqa: F401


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
