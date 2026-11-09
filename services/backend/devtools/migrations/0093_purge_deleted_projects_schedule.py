"""Data migration: register the soft-delete purge as a Celery Beat periodic task.

Mirrors 0027 exactly (IntervalSchedule + update_or_create, idempotent).

Every 10 minutes, not every 5: stage 1 (revoke secrets once the box confirms the unit is down)
is the only time-sensitive half, and the converger's own timer is 60s, so a 10-minute pass adds
at most ten minutes between "unit down" and "token destroyed" while halving the polling cost of a
task that usually has nothing to do. Stage 2 is bounded by a 30-day grace period, where the
interval is irrelevant.
"""
import json

from django.db import migrations


TASK_NAME = 'Purge soft-deleted projects'
TASK_PATH = 'devtools.tasks.purge_deleted_projects'
INTERVAL_EVERY = 10
INTERVAL_PERIOD = 'minutes'


def create_purge_schedule(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')

    schedule, _ = IntervalSchedule.objects.get_or_create(
        every=INTERVAL_EVERY,
        period=INTERVAL_PERIOD,
    )
    PeriodicTask.objects.update_or_create(
        name=TASK_NAME,
        defaults={
            'task': TASK_PATH,
            'interval': schedule,
            'args': json.dumps([]),
            'enabled': True,
        },
    )


def remove_purge_schedule(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    PeriodicTask.objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0092_project_soft_delete'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_purge_schedule, reverse_code=remove_purge_schedule),
    ]
