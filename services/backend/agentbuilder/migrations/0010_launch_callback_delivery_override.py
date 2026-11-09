"""Record the launch_run node's delivery override on WorkflowRunCallback.

`delivery_mode` (pr|branch) + `delivery_base_branch` capture what the coding-agent
node asked for (per-node delivery, overriding the project default). Provenance +
resume context; the runner's actual delivery is stamped on the Run at claim.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0009_launch_callback_reaper_beat'),
    ]

    operations = [
        migrations.AddField(
            model_name='workflowruncallback',
            name='delivery_mode',
            field=models.CharField(default='pr', max_length=10),
        ),
        migrations.AddField(
            model_name='workflowruncallback',
            name='delivery_base_branch',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
    ]
