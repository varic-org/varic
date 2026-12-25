"""A workspace holds one Teams tenant too: the one-per-workspace constraint covers GitHub, Slack
and Teams."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0033_connection_access'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='connection',
            name='one_github_or_slack_per_workspace',
        ),
        migrations.AddConstraint(
            model_name='connection',
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ('integration__in', ['github', 'slack', 'teams']), ('project__isnull', True)
                ),
                fields=('workspace', 'integration'),
                name='one_github_or_chat_per_workspace',
            ),
        ),
    ]
