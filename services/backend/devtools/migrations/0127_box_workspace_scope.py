"""Box work becomes tenant-scoped: a box belongs to a workspace, a project to one box.

Before this, any enabled box could claim any project's queued unit -- on a multi-tenant
deployment that is one customer's machine cloning another customer's repo. The claim now
scopes on `project.box = host` and `workspace = host.workspace`; a box left NULL by the
backfill claims nothing.

Order matters: duplicates are ended BEFORE the partial unique constraint exists, and the
backfill runs LAST, after every ALTER on these tables (Postgres refuses an ALTER TABLE with
pending FK trigger events from earlier row updates in the same transaction).
"""

import django.db.models.deletion
from django.db import migrations, models

SUPERSEDED = 'Replaced by a newer run of the same work.'


def end_duplicate_active_units(apps, schema_editor):
    HostWork = apps.get_model('devtools', 'HostWork')
    seen = set()
    for work in HostWork.objects.filter(state__in=['queued', 'running']).order_by('id'):
        key = (work.project_id, work.kind)
        if key in seen:
            HostWork.objects.filter(pk=work.pk).update(
                state='failed', reason=SUPERSEDED, error_kind='superseded', lease_expires_at=None
            )
        seen.add(key)


def backfill(apps, schema_editor):
    from devtools.models.runs.worker_host import backfill_box_workspaces

    backfill_box_workspaces(
        apps.get_model('devtools', 'WorkerHost'),
        apps.get_model('devtools', 'WorkerHostProject'),
        apps.get_model('devtools', 'Project'),
        apps.get_model('devtools', 'HostWork'),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0126_host_work'),
    ]

    operations = [
        migrations.RunPython(end_duplicate_active_units, reverse_code=migrations.RunPython.noop),
        migrations.AddField(
            model_name='hostwork',
            name='attempt',
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name='hostwork',
            name='workspace',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='host_work', to='devtools.workspace'),
        ),
        migrations.AddField(
            model_name='project',
            name='box',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='projects', to='devtools.workerhost'),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='workspace',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='boxes', to='devtools.workspace'),
        ),
        migrations.AlterField(
            model_name='hostwork',
            name='kind',
            field=models.CharField(choices=[('setup', 'Work out how to run this project'), ('tickets', 'Work the queued tickets'), ('rulebook_scan', "Learn this repo's conventions")], default='setup', max_length=20),
        ),
        migrations.AlterField(
            model_name='workerhost',
            name='name',
            field=models.CharField(max_length=100),
        ),
        migrations.AddIndex(
            model_name='hostwork',
            index=models.Index(fields=['workspace', 'state', 'kind', 'id'], name='hostwork_ws_claim_idx'),
        ),
        migrations.AddConstraint(
            model_name='hostwork',
            constraint=models.UniqueConstraint(condition=models.Q(('state__in', ['queued', 'running'])), fields=('project', 'kind'), name='one_active_unit_per_project_kind'),
        ),
        migrations.AddConstraint(
            model_name='workerhost',
            constraint=models.UniqueConstraint(fields=('workspace', 'name'), name='one_box_name_per_workspace'),
        ),
        migrations.RunPython(backfill, reverse_code=migrations.RunPython.noop),
    ]
