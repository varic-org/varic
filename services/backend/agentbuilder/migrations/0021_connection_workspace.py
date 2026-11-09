"""A `Connection` belongs to a workspace; `project` NULL makes it the workspace's own.

Every existing row is a project's, so `workspace` is filled from its project and nothing else
changes. Kept nullable, like `Project.workspace` itself: a project that predates workspaces
has none, and an upgrade must never fail on it.

Reversing deletes the workspace-level rows (they have no project to belong to), then makes
`project` required again. `devtools.0161` copies the workspace's Anthropic key back first.
"""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def fill_workspace(apps, schema_editor):
    Connection = apps.get_model('agentbuilder', 'Connection')
    Project = apps.get_model('devtools', 'Project')
    of_project = Project.objects.filter(pk=OuterRef('project_id')).values('workspace_id')[:1]
    Connection.objects.update(workspace_id=Subquery(of_project))


def drop_workspace_rows(apps, schema_editor):
    apps.get_model('agentbuilder', 'Connection').objects.filter(project__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0020_drop_agent_era_tables'),
        ('devtools', '0158_agent_memory_pending'),
    ]

    operations = [
        migrations.AddField(
            model_name='connection',
            name='workspace',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='agent_connections',
                to='devtools.workspace',
            ),
        ),
        migrations.RunPython(fill_workspace, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='connection',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='agent_connections',
                to='devtools.project',
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_workspace_rows),
    ]
