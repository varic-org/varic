"""
Data migration: register the codebase-rulebook M2 scan-reclaim Celery Beat task.

  - reclaim_stale_scans : every 60s  (lease reclaim for wedged scans)

Idempotent — update_or_create by name. Routes to the 'provisioning' queue via
CELERY_TASK_ROUTES; the worker must consume `-Q default,provisioning`.
"""
import json

from django.db import migrations


TASKS = [
    ('Reclaim stale rulebook scans', 'devtools.tasks.reclaim_stale_scans', 60, 'seconds'),
]


def create_schedules(apps, schema_editor):
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')

    for name, path, every, period in TASKS:
        schedule, _ = IntervalSchedule.objects.get_or_create(every=every, period=period)
        PeriodicTask.objects.update_or_create(
            name=name,
            defaults={
                'task': path,
                'interval': schedule,
                'args': json.dumps([]),
                'enabled': True,
            },
        )


def remove_schedules(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    PeriodicTask.objects.filter(name__in=[t[0] for t in TASKS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0042_project_rulebook_enabled'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedules, reverse_code=remove_schedules),
    ]
