"""A rulebook scan is a unit of worker work.

The scan's own lease columns and the beat row that swept them are dropped: the unit holds the
lease and the attempts. A scan caught mid-flight goes back to pending, and every pending
rulebook of a project that has its rulebook on gets its unit.

No reverse: the dropped columns held only a claim in flight.
"""

from django.db import migrations

BEAT = 'devtools.tasks.reclaim_stale_scans'
ACTIVE = ('queued', 'running')


def forwards(apps, schema_editor):
    ProjectRulebook = apps.get_model('devtools', 'ProjectRulebook')
    HostWork = apps.get_model('devtools', 'HostWork')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')

    PeriodicTask.objects.filter(task=BEAT).delete()
    ProjectRulebook.objects.filter(scan_state='scanning').update(scan_state='pending')
    held = set(
        HostWork.objects.filter(kind='rulebook_scan', state__in=ACTIVE).values_list(
            'project_id', flat=True
        )
    )
    waiting = ProjectRulebook.objects.filter(
        scan_state='pending', project__rulebook_enabled=True, project__deleted_at__isnull=True
    ).select_related('project')
    for rulebook in waiting:
        if rulebook.project_id not in held:
            HostWork.objects.create(
                project_id=rulebook.project_id,
                workspace_id=rulebook.project.workspace_id,
                kind='rulebook_scan',
            )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0214_extension_builds_on_the_agent_only'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveField(model_name='projectrulebook', name='scan_attempts'),
        migrations.RemoveField(model_name='projectrulebook', name='scan_heartbeat_at'),
        migrations.RemoveField(model_name='projectrulebook', name='scan_id'),
        migrations.RemoveField(model_name='projectrulebook', name='scan_lease_expires_at'),
        migrations.RemoveField(model_name='projectrulebook', name='scan_started_at'),
    ]
