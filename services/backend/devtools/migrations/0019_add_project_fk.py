from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def backfill_projects(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    Project = apps.get_model('devtools', 'Project')
    DevToolsTicket = apps.get_model('devtools', 'DevToolsTicket')
    DevToolsAgent = apps.get_model('devtools', 'DevToolsAgent')
    DevToolsConversation = apps.get_model('devtools', 'DevToolsConversation')
    RunJob = apps.get_model('devtools', 'RunJob')

    owner_ids = set()
    for model in (DevToolsTicket, DevToolsAgent, DevToolsConversation, RunJob):
        owner_ids.update(model.objects.values_list('owner_id', flat=True))

    if not owner_ids:
        return

    owner_to_project = {}
    for owner_id in owner_ids:
        user = User.objects.get(pk=owner_id)
        project = Project.objects.create(
            owner_id=owner_id,
            name=f"{user.username}'s Project",
            github_repo='',
        )
        owner_to_project[owner_id] = project.id

    for owner_id, project_id in owner_to_project.items():
        DevToolsTicket.objects.filter(owner_id=owner_id).update(project_id=project_id)
        DevToolsAgent.objects.filter(owner_id=owner_id).update(project_id=project_id)
        DevToolsConversation.objects.filter(owner_id=owner_id).update(project_id=project_id)
        RunJob.objects.filter(owner_id=owner_id).update(project_id=project_id)


def reverse_backfill(apps, schema_editor):
    DevToolsTicket = apps.get_model('devtools', 'DevToolsTicket')
    DevToolsAgent = apps.get_model('devtools', 'DevToolsAgent')
    DevToolsConversation = apps.get_model('devtools', 'DevToolsConversation')
    RunJob = apps.get_model('devtools', 'RunJob')

    DevToolsTicket.objects.all().update(project_id=None)
    DevToolsAgent.objects.all().update(project_id=None)
    DevToolsConversation.objects.all().update(project_id=None)
    RunJob.objects.all().update(project_id=None)


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('devtools', '0018_project'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsticket',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='tickets',
                to='devtools.project',
            ),
        ),
        migrations.AddField(
            model_name='devtoolsagent',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='agents',
                to='devtools.project',
            ),
        ),
        migrations.AddField(
            model_name='devtoolsconversation',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='conversations',
                to='devtools.project',
            ),
        ),
        migrations.AddField(
            model_name='runjob',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='run_jobs',
                to='devtools.project',
            ),
        ),
        migrations.RunPython(backfill_projects, reverse_backfill),
        migrations.AlterField(
            model_name='devtoolsticket',
            name='project',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='tickets',
                to='devtools.project',
            ),
        ),
        migrations.AlterField(
            model_name='devtoolsagent',
            name='project',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='agents',
                to='devtools.project',
            ),
        ),
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='project',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='conversations',
                to='devtools.project',
            ),
        ),
        migrations.AlterField(
            model_name='runjob',
            name='project',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='run_jobs',
                to='devtools.project',
            ),
        ),
    ]
