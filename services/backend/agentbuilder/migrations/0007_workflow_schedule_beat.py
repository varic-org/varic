"""Register the workflow cron-scheduler Celery Beat task (every 60s).

Idempotent — update_or_create by name. Runs on the default queue (the celery
worker consumes it). Drives agentbuilder.tasks.tick_workflow_schedules.
"""
import json

from django.db import migrations

TASK_NAME = 'Tick workflow cron schedules'
TASK_PATH = 'agentbuilder.tasks.tick_workflow_schedules'


def create_schedule(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    schedule, _ = IntervalSchedule.objects.get_or_create(every=60, period='seconds')
    PeriodicTask.objects.update_or_create(
        name=TASK_NAME,
        defaults={'task': TASK_PATH, 'interval': schedule, 'args': json.dumps([]), 'enabled': True},
    )


def remove_schedule(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    PeriodicTask.objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0006_workflowdefinition_last_scheduled_at'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedule, reverse_code=remove_schedule),
    ]
