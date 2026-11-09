"""Add the 'handled' terminal status to WorkflowRun.

'handled' = the run completed but at least one node failed and was routed down a
'failure' edge (per-node on_failure='continue') instead of failing the whole run.
Honest workflow status Wave 2.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0010_launch_callback_delivery_override'),
    ]

    operations = [
        migrations.AlterField(
            model_name='workflowrun',
            name='status',
            field=models.CharField(choices=[('running', 'Running'), ('awaiting_approval', 'Awaiting approval'), ('done', 'Done'), ('failed', 'Failed'), ('rejected', 'Rejected'), ('handled', 'Handled')], default='running', max_length=20),
        ),
    ]
