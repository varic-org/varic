"""Register the launch-callback TTL reaper Celery Beat task (every 10 min).

Idempotent — update_or_create by name. Runs on the default queue (the celery
worker consumes it). Drives agentbuilder.tasks.reap_stale_launch_callbacks:
fails workflows parked on a coding run that never reported back within the TTL.
"""
import json

from django.db import migrations

TASK_NAME = 'Reap stale workflow launch callbacks'
TASK_PATH = 'agentbuilder.tasks.reap_stale_launch_callbacks'


def create_schedule(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    schedule, _ = IntervalSchedule.objects.get_or_create(every=600, period='seconds')
    PeriodicTask.objects.update_or_create(
        name=TASK_NAME,
        defaults={'task': TASK_PATH, 'interval': schedule, 'args': json.dumps([]), 'enabled': True},
    )


def remove_schedule(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    PeriodicTask.objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0008_workflow_run_callback'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedule, reverse_code=remove_schedule),
    ]
