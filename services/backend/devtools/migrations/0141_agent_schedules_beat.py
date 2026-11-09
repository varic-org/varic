"""Fire cloud agents' schedules every minute (`devtools.tasks.fire_agent_schedules`). A schedule
set for 09:00 fires within a minute of it. Idempotent — update_or_create by name."""

import json

from django.db import migrations

TASK_NAME = 'Fire agent schedules'
TASK_PATH = 'devtools.tasks.fire_agent_schedules'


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
        ('devtools', '0140_agent_triggers'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedule, reverse_code=remove_schedule),
    ]
