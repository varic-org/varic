"""Agents live in the workspace: a name is unique within it (any case), and deleting a project
no longer takes its agents with it on its own (`project` SET_NULL; the delete asks).

Agents made in different projects of one workspace may share a name today. The later ones
are renamed "<name> (2)", "<name> (3)" ... before the constraint lands; nothing else changes.
Reversing drops the constraint and keeps the new names.
"""

import django.db.models.deletion
import django.db.models.functions.text
from django.db import migrations, models

NAME_MAX = 200


def renames(rows) -> dict:
    """{id: new name} for `rows` [(id, workspace_id, name)], oldest first: the first of each
    name (any case) in a workspace keeps it, every later one gets the lowest free " (n)"."""
    taken = {(ws, name.lower()) for _, ws, name in rows}
    seen, out = set(), {}
    for pk, ws, name in rows:
        if (ws, name.lower()) not in seen:
            seen.add((ws, name.lower()))
            continue
        n = 2
        while True:
            suffix = f' ({n})'
            fresh = name[: NAME_MAX - len(suffix)] + suffix
            if (ws, fresh.lower()) not in taken:
                break
            n += 1
        taken.add((ws, fresh.lower()))
        seen.add((ws, fresh.lower()))
        out[pk] = fresh
    return out


def dedupe(apps, schema_editor):
    Agent = apps.get_model('devtools', 'Agent')
    rows = Agent.objects.filter(workspace__isnull=False).order_by('id')
    for pk, name in renames(list(rows.values_list('id', 'workspace_id', 'name'))).items():
        Agent.objects.filter(pk=pk).update(name=name)


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0167_projectless_work'),
    ]

    operations = [
        migrations.AlterField(
            model_name='agent',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='agents',
                to='devtools.project',
            ),
        ),
        migrations.RunPython(dedupe, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='agent',
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower('name'),
                models.F('workspace'),
                name='agent_name_unique_in_workspace',
            ),
        ),
    ]
