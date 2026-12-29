"""The Slack and Teams channels an agent posts in without asking."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0225_claude_5_6'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='posts_to',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
