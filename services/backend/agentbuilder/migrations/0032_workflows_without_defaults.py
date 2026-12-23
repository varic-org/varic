"""A workflow is a user's own: no built-in workflows, and no step that waits on a ticket.

A run still in flight that belongs to a built-in workflow, or holds a removed step,
is failed with the reason. The built-in workflows are deleted; their past runs stay. A
workflow that stays loses its removed steps and the links into and out of them. The beat
row for the ticket-wait reaper goes, and so do the table and columns only these used.

No reverse: the deleted workflows and steps cannot run.
"""

from django.db import migrations

ENDED = 'This workflow was removed in an update, so the run could not finish.'
STEP_GONE = 'A step of this run was removed in an update, so the run could not finish.'
REMOVED_STEPS = (
    'launch_run',
    'await_tickets',
    'queue_changes',
    'report_build',
    'branch',
    'propose',
    'propose_comments',
    'propose_resets',
    'ask_questions',
    'resolve_marks',
)
REMOVED_ACTION = 'land_fix'
LIVE = ('running', 'awaiting_approval')
REAPER = 'agentbuilder.tasks.reap_stale_launch_callbacks'


def _removed(node):
    """Whether a node, as a definition stores it or as a run's spec does, is a removed step."""
    if node.get('type') in REMOVED_STEPS:
        return True
    config = node.get('config') or {}
    capability = (config.get('cfg') or config).get('capability') or node.get('capability')
    return node.get('type') == 'action' and capability == REMOVED_ACTION


def forwards(apps, schema_editor):
    from django.utils import timezone

    WorkflowDefinition = apps.get_model('agentbuilder', 'WorkflowDefinition')
    WorkflowRun = apps.get_model('agentbuilder', 'WorkflowRun')
    NodeRun = apps.get_model('agentbuilder', 'NodeRun')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')

    now = timezone.now()

    def fail(run_ids, reason):
        settled = {'error': reason, 'completed_at': now, 'updated_at': now}
        NodeRun.objects.filter(run_id__in=run_ids, status__in=LIVE).update(
            status='failed', **settled
        )
        WorkflowRun.objects.filter(id__in=run_ids).update(status='failed', **settled)

    built_in = set(
        WorkflowRun.objects.filter(status__in=LIVE, definition__kind='default').values_list(
            'id', flat=True
        )
    )
    waiting = NodeRun.objects.filter(run__status__in=LIVE, status__in=('pending', *LIVE))
    parked = set(waiting.filter(node_type__in=REMOVED_STEPS).values_list('run_id', flat=True))
    for run_id, spec in WorkflowRun.objects.filter(status__in=LIVE).values_list('id', 'spec'):
        if any(_removed(n) for n in (spec or {}).get('nodes', [])):
            parked.add(run_id)
    fail(built_in, ENDED)
    fail(parked - built_in, STEP_GONE)

    WorkflowDefinition.objects.filter(kind='default').delete()
    for definition in WorkflowDefinition.objects.all():
        gone = {n.get('id') for n in definition.nodes if _removed(n)}
        if not gone:
            continue
        definition.nodes = [n for n in definition.nodes if n.get('id') not in gone]
        definition.edges = [
            e
            for e in definition.edges
            if e.get('source') not in gone and e.get('target') not in gone
        ]
        definition.save(update_fields=['nodes', 'edges'])
    PeriodicTask.objects.filter(task=REAPER).delete()


class Migration(migrations.Migration):
    # Rows other tables point at are deleted, then the table is altered: on Postgres that is
    # "pending trigger events" inside one transaction, so each step commits on its own.
    atomic = False

    dependencies = [
        ('agentbuilder', '0031_workflows_without_slack'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.DeleteModel(
            name='WorkflowRunCallback',
        ),
        migrations.RemoveConstraint(
            model_name='workflowdefinition',
            name='uniq_default_workflow_per_project',
        ),
        migrations.RemoveField(
            model_name='workflowdefinition',
            name='customized',
        ),
        migrations.RemoveField(
            model_name='workflowdefinition',
            name='hidden',
        ),
        migrations.RemoveField(
            model_name='workflowdefinition',
            name='kind',
        ),
        migrations.RemoveField(
            model_name='workflowdefinition',
            name='seed_key',
        ),
    ]
