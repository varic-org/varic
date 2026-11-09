"""Register the unclaimed-extension-build TTL reaper Celery Beat task (every 10 min).

Idempotent — update_or_create by name. Runs on the default queue (the celery worker
consumes it). Drives devtools.tasks.reap_stale_extension_builds: settles extension
builds whose envelope ticket no runner claimed within EXTENSION_UNCLAIMED_TTL (24h),
so a local project whose varic-runner is off fails loudly instead of pending forever.
"""
import json

from django.db import migrations

TASK_NAME = 'Reap unclaimed extension builds'
TASK_PATH = 'devtools.tasks.reap_stale_extension_builds'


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
        ('devtools', '0103_runnertoken_last_seen_at'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedule, reverse_code=remove_schedule),
    ]
