from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('agentbuilder', '0023_connection_workspace_only')]

    operations = [
        migrations.AddConstraint(
            model_name='connection',
            constraint=models.UniqueConstraint(
                condition=models.Q(project__isnull=True, integration__in=['github', 'slack']),
                fields=('workspace', 'integration'),
                name='one_github_or_slack_per_workspace',
            ),
        ),
    ]
