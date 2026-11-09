"""
Data migration: register the run-reaper Celery Beat periodic task.

Runs every 5 minutes (IntervalSchedule). Idempotent — uses get_or_create.
"""
import json

from django.db import migrations


TASK_NAME = 'Reap expired run leases'
TASK_PATH = 'devtools.tasks.reap_expired_runs'
INTERVAL_EVERY = 5
INTERVAL_PERIOD = 'minutes'


def create_reaper_schedule(apps, schema_editor):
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


def remove_reaper_schedule(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    PeriodicTask.objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0026_runjob_lease_fields'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_reaper_schedule, reverse_code=remove_reaper_schedule),
    ]
