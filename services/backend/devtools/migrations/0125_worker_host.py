import django.db.models.deletion
from django.db import migrations, models

import devtools.models.runs.worker_host


def backfill_hosts_from_runner_instances(WorkerHostModel, EdgeModel, RunnerInstanceModel):
    """One WorkerHost per distinct `RunnerInstance.host`, so the existing fleet appears
    in the new model on day one and an operator can adopt a box by reading its token
    out of the console. Idempotent — a box that already has a row keeps its token.

    Inlined here when the fleet (and RunnerInstance) was deleted: only this migration
    still needs it.
    """
    for host_name in sorted(
        set(RunnerInstanceModel.objects.exclude(host='').values_list('host', flat=True))
    ):
        host, _ = WorkerHostModel.objects.get_or_create(
            name=host_name, defaults={'work_kinds': ['tickets'], 'enabled': True}
        )
        project_ids = set(
            RunnerInstanceModel.objects.filter(host=host_name).values_list('project_id', flat=True)
        )
        for project_id in sorted(project_ids):
            EdgeModel.objects.get_or_create(
                host=host, project_id=project_id, defaults={'allowed': True}
            )


def adopt_existing_fleet(apps, schema_editor):
    """One WorkerHost per distinct RunnerInstance.host, so the fleet running today
    appears in the new model on day one. An operator adopts a box by reading its new
    token out of the console.
    """
    backfill_hosts_from_runner_instances(
        apps.get_model('devtools', 'WorkerHost'),
        apps.get_model('devtools', 'WorkerHostProject'),
        apps.get_model('devtools', 'RunnerInstance'),
    )


def unadopt(apps, schema_editor):
    """Reverse is a no-op: CreateModel's own reverse drops both tables."""


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0124_setup_run_state'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkerHost',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=100, unique=True)),
                (
                    'token',
                    models.CharField(
                        default=devtools.models.runs.worker_host.generate_worker_host_token,
                        max_length=64,
                        unique=True,
                    ),
                ),
                ('enabled', models.BooleanField(default=True)),
                ('work_kinds', models.JSONField(default=list)),
                ('max_concurrent', models.PositiveIntegerField(default=1)),
                ('last_seen_at', models.DateTimeField(blank=True, null=True)),
                ('observed_at', models.DateTimeField(blank=True, null=True)),
                ('agent_version', models.CharField(blank=True, default='', max_length=40)),
                ('container_runtime', models.CharField(blank=True, default='', max_length=20)),
                ('runtime_version', models.CharField(blank=True, default='', max_length=40)),
                ('isolation', models.JSONField(default=dict)),
                ('isolation_at', models.DateTimeField(blank=True, null=True)),
                ('disk_free_gb', models.IntegerField(default=0)),
                ('workspace_root', models.CharField(blank=True, default='', max_length=255)),
                ('last_error', models.TextField(blank=True, default='')),
            ],
            options={'ordering': ['name']},
        ),
        migrations.CreateModel(
            name='WorkerHostProject',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('allowed', models.BooleanField(default=True)),
                ('work_kinds', models.JSONField(default=list)),
                (
                    'host',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='assignments',
                        to='devtools.workerhost',
                    ),
                ),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='worker_hosts',
                        to='devtools.project',
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name='workerhostproject',
            constraint=models.UniqueConstraint(
                fields=('host', 'project'), name='one_edge_per_host_project'
            ),
        ),
        migrations.RunPython(adopt_existing_fleet, unadopt),
    ]
