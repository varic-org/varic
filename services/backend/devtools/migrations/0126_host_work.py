"""HostWork -- one unit of work a box claims -- plus the beat row that sweeps it.

The schedule ships IN THE MIGRATION (`0043_rulebook_scan_beat`'s precedent) rather than as a
deploy step. A sweeper that has to be registered by hand on every deployment is a sweeper
that is missing on one, and the failure it covers -- a box that dies mid-run -- is invisible
precisely on the deployment where nobody remembered.

Routed to the `provisioning` queue by CELERY_TASK_ROUTES; the worker must consume
`-Q default,provisioning`, which it already does for `reclaim_stale_scans`.
"""

import json

import django.db.models.deletion
from django.db import migrations, models

TASKS = [
    ('Reclaim stale worker-box work', 'devtools.tasks.reclaim_stale_work', 60, 'seconds'),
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
        ('devtools', '0125_worker_host'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.CreateModel(
            name='HostWork',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('kind', models.CharField(choices=[('setup', 'Work out how to run this project')], default='setup', max_length=20)),
                ('state', models.CharField(choices=[('queued', 'Queued'), ('running', 'Running'), ('done', 'Done'), ('failed', 'Failed')], default='queued', max_length=16)),
                ('ref', models.CharField(blank=True, default='', max_length=200)),
                ('image', models.CharField(blank=True, default='', max_length=200)),
                ('claimed_at', models.DateTimeField(blank=True, null=True)),
                ('ended_at', models.DateTimeField(blank=True, null=True)),
                ('lease_expires_at', models.DateTimeField(blank=True, null=True)),
                ('frame_seq', models.PositiveIntegerField(default=0)),
                ('frames', models.JSONField(blank=True, default=list)),
                ('phase', models.CharField(blank=True, default='', max_length=40)),
                ('port', models.PositiveIntegerField(blank=True, null=True)),
                ('cancel_requested', models.BooleanField(default=False)),
                ('error_kind', models.CharField(blank=True, default='', max_length=40)),
                ('reason', models.TextField(blank=True, default='')),
                ('result', models.JSONField(blank=True, default=dict)),
                ('host', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='work', to='devtools.workerhost')),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='host_work', to='devtools.project')),
            ],
            options={
                'ordering': ['id'],
                'indexes': [models.Index(fields=['state', 'kind', 'id'], name='hostwork_claim_idx')],
            },
        ),
        migrations.RunPython(create_schedules, reverse_code=remove_schedules),
    ]
