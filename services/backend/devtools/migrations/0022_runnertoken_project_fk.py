from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def backfill_runnertoken_project(apps, schema_editor):
    RunnerToken = apps.get_model('devtools', 'RunnerToken')
    Project = apps.get_model('devtools', 'Project')
    for token in RunnerToken.objects.all():
        project = Project.objects.filter(owner_id=token.user_id).order_by('created_at').first()
        if project is not None:
            token.project_id = project.pk
            token.save(update_fields=['project_id'])


def reverse_backfill_runnertoken(apps, schema_editor):
    RunnerToken = apps.get_model('devtools', 'RunnerToken')
    RunnerToken.objects.all().update(project_id=None)


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ('devtools', '0021_scope_agent_ids'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='runnertoken',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='runner_tokens',
                to='devtools.project',
            ),
        ),
        migrations.RunPython(backfill_runnertoken_project, reverse_backfill_runnertoken),
        migrations.AlterField(
            model_name='runnertoken',
            name='project',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='runner_tokens',
                to='devtools.project',
            ),
        ),
        migrations.RemoveField(
            model_name='runnertoken',
            name='user',
        ),
    ]
