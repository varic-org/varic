"""Register the unclaimed-crop sweeper (hourly).

Orphans are NEW: upload-first (0106) lets an asset exist before any packet names it, so a
designer who crops and never presses Build leaves bytes with nothing pointing at them. The
build's CASCADE used to be the whole lifecycle; this is the other half.

Hourly, not every 10 minutes like the build reaper: the TTL it enforces is 24h, so a tighter
beat buys nothing and only wakes the worker. Idempotent — update_or_create by name.
"""

import json

from django.db import migrations

TASK_NAME = 'Sweep unclaimed extension assets'
TASK_PATH = 'devtools.sweep_unclaimed_extension_assets'


def create_schedule(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    schedule, _ = IntervalSchedule.objects.get_or_create(every=3600, period='seconds')
    PeriodicTask.objects.update_or_create(
        name=TASK_NAME,
        defaults={'task': TASK_PATH, 'interval': schedule, 'args': json.dumps([]), 'enabled': True},
    )


def remove_schedule(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    PeriodicTask.objects.filter(name=TASK_NAME).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0106_extension_assets_independent'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedule, reverse_code=remove_schedule),
    ]
