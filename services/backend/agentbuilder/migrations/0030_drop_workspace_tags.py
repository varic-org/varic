"""The desktop's per-hosted-workspace tag leaves connections and skills: a personal workspace
is the desktop's own, never a hosted one's shadow."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0029_step_models_2026_12'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='connection',
            name='one_github_or_slack_per_workspace',
        ),
        migrations.RemoveConstraint(
            model_name='connection',
            name='one_github_or_slack_per_cloud_workspace',
        ),
        migrations.RemoveField(
            model_name='connection',
            name='cloud_workspace_id',
        ),
        migrations.RemoveField(
            model_name='skill',
            name='cloud_workspace_id',
        ),
        migrations.AddConstraint(
            model_name='connection',
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ('integration__in', ['github', 'slack']), ('project__isnull', True)
                ),
                fields=('workspace', 'integration'),
                name='one_github_or_slack_per_workspace',
            ),
        ),
    ]
