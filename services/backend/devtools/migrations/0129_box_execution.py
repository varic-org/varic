"""Where a workspace's tickets run (`Workspace.runs_on`), and which runner a box ships.

Additive and reversible. Every workspace starts on the fleet; nothing here moves one.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0128_box_tokens'),
    ]

    operations = [
        migrations.AddField(
            model_name='workspace',
            name='runs_on',
            field=models.CharField(
                choices=[('fleet', 'The shared fleet'), ('box', "The workspace's own boxes")],
                default='fleet',
                max_length=8,
            ),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='runner_version',
            field=models.CharField(blank=True, default='', max_length=40),
        ),
    ]
