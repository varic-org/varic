"""`RunSession.merge_state` gains `delivering`: a workstream whose branch the runner is
pushing again after a run's own delivery was refused (`devtools/api/delivery.py`). A choice
only; no column changes.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0140_feedback_forward_state'),
    ]

    operations = [
        migrations.AlterField(
            model_name='runsession',
            name='merge_state',
            field=models.CharField(
                choices=[
                    ('idle', 'Idle'),
                    ('syncing', 'Syncing'),
                    ('conflict', 'Conflict'),
                    ('shipping', 'Shipping'),
                    ('delivering', 'Delivering'),
                    ('shipped', 'Shipped'),
                    ('shipped_to_branch', 'Shipped to branch'),
                ],
                default='idle',
                max_length=20,
            ),
        ),
    ]
