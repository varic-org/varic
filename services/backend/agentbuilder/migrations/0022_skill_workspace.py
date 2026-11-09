"""A `Skill` belongs to a workspace, and every workflow in the workspace's projects sees it.
`project` becomes optional (where an older row was made); deleting that project keeps it.

Every existing row is a project's, so `workspace` is filled from its project and nothing else
changes: the copies older code seeded into each project stay, as rows (no merge on upgrade).
A project that predates workspaces has none, and its skills go to their author's first
workspace -- where they are listed, edited and deleted; the project's workflows still read
them (`skills_for`).

Reversing gives each row with no project back to its workspace's oldest live project, deletes
the ones that have none, then makes `project` required again.
"""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def fill_workspace(apps, schema_editor):
    Skill = apps.get_model('agentbuilder', 'Skill')
    Project = apps.get_model('devtools', 'Project')
    of_project = Project.objects.filter(pk=OuterRef('project_id')).values('workspace_id')[:1]
    Skill.objects.filter(project__isnull=False).update(workspace_id=Subquery(of_project))
    Membership = apps.get_model('devtools', 'WorkspaceMembership')
    authors = (
        Membership.objects.filter(user_id=OuterRef('owner_id'), status='active')
        .order_by('id')
        .values('workspace_id')[:1]
    )
    Skill.objects.filter(workspace__isnull=True).update(workspace_id=Subquery(authors))


def back_to_a_project(apps, schema_editor):
    Skill = apps.get_model('agentbuilder', 'Skill')
    Project = apps.get_model('devtools', 'Project')
    oldest = (
        Project.objects.filter(workspace_id=OuterRef('workspace_id'), deleted_at__isnull=True)
        .order_by('id')
        .values('id')[:1]
    )
    loose = Skill.objects.filter(project__isnull=True)
    loose.update(project_id=Subquery(oldest))
    loose.delete()


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0021_connection_workspace'),
        ('devtools', '0158_agent_memory_pending'),
    ]

    operations = [
        migrations.AddField(
            model_name='skill',
            name='workspace',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='agent_skills',
                to='devtools.workspace',
            ),
        ),
        migrations.RunPython(fill_workspace, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='skill',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='agent_skills',
                to='devtools.project',
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, back_to_a_project),
    ]
