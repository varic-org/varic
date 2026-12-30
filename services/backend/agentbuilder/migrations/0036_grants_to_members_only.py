"""A connection limited to chosen people names members only: an agent uses its asker's access, or
its builder's, never a grant of its own."""

import django.db.models.deletion
from django.db import migrations, models


def forwards(apps, schema_editor):
    apps.get_model('agentbuilder', 'ConnectionGrant').objects.filter(
        membership__isnull=True
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0035_steps_on_claude_5_6'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name='connectiongrant',
            name='one_grant_per_connection_agent',
        ),
        migrations.RemoveConstraint(
            model_name='connectiongrant',
            name='grant_to_member_or_agent',
        ),
        migrations.RemoveField(
            model_name='connectiongrant',
            name='agent',
        ),
        migrations.AlterField(
            model_name='connectiongrant',
            name='membership',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='connection_grants',
                to='devtools.workspacemembership',
            ),
        ),
    ]
