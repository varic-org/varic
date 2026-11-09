"""
Data migration: register the M3 provisioning Celery Beat periodic tasks.

  - reconcile_runner_failures : every 60s  (retry scheduler)
  - evaluate_runner_capacity  : every 30s  (concurrency gate)

Idempotent — update_or_create by name. Both route to the 'provisioning' queue via
CELERY_TASK_ROUTES; the worker must consume `-Q default,provisioning`.
"""
import json

from django.db import migrations


TASKS = [
    ('Reconcile runner failures', 'devtools.tasks.reconcile_runner_failures', 60, 'seconds'),
    ('Evaluate runner capacity', 'devtools.tasks.evaluate_runner_capacity', 30, 'seconds'),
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
        ('devtools', '0039_runner_token_unique'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(create_schedules, reverse_code=remove_schedules),
    ]
