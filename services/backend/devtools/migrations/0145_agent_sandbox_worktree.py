"""An agent may run straight on its box instead of in the sandbox, and give each chat its own git
worktree: the same two settings a desktop agent has."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0144_boxes_run_agents')]

    operations = [
        migrations.AddField('agent', 'sandbox', models.BooleanField(default=True)),
        migrations.AddField('agent', 'worktree', models.BooleanField(default=False)),
    ]
