"""Work with no project (`execution`): an agent, its box work and its model usage belong to a
workspace, and the project is optional.

- `Agent.workspace` (filled from its project) and `Agent.box` ("Runs on"); `Agent.project`
  may be NULL.
- `HostWork.project` may be NULL; `HostWork.workspace` is filled from the project where an
  older row left it empty.
- `JobLlmToken` / `LlmProxyUsage`: `project` may be NULL, `workspace` stamped.

Every step reverses. Going back first removes the rows with no project, which the older
schema cannot hold, so the desktop upgrade gate can roll back over a database holding a
project and come forward again.
"""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery

FILLED = ('Agent', 'HostWork', 'JobLlmToken', 'LlmProxyUsage')


def fill_workspace(apps, schema_editor):
    Project = apps.get_model('devtools', 'Project')
    of_project = Project.objects.filter(pk=OuterRef('project_id')).values('workspace_id')[:1]
    for name in FILLED:
        model = apps.get_model('devtools', name)
        model.objects.filter(workspace__isnull=True, project__isnull=False).update(
            workspace_id=Subquery(of_project)
        )


def drop_projectless(apps, schema_editor):
    for name in reversed(FILLED):
        apps.get_model('devtools', name).objects.filter(project__isnull=True).delete()


def _optional_project(model):
    return migrations.AlterField(
        model_name=model,
        name='project',
        field=models.ForeignKey(
            blank=True,
            null=True,
            on_delete=django.db.models.deletion.CASCADE,
            related_name={'agent': 'agents', 'hostwork': 'host_work'}.get(model, '+'),
            to='devtools.project',
        ),
    )


def _workspace(model, related_name='+'):
    return migrations.AddField(
        model_name=model,
        name='workspace',
        field=models.ForeignKey(
            blank=True,
            null=True,
            on_delete=django.db.models.deletion.CASCADE,
            related_name=related_name,
            to='devtools.workspace',
        ),
    )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0166_conversation_workspace'),
    ]

    operations = [
        _workspace('agent', 'agents'),
        migrations.AddField(
            model_name='agent',
            name='box',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to='devtools.workerhost',
            ),
        ),
        _workspace('jobllmtoken'),
        _workspace('llmproxyusage'),
        _optional_project('agent'),
        _optional_project('hostwork'),
        _optional_project('jobllmtoken'),
        _optional_project('llmproxyusage'),
        migrations.RunPython(fill_workspace, migrations.RunPython.noop),
        migrations.RunPython(migrations.RunPython.noop, drop_projectless),
    ]
