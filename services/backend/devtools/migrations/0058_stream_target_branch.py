# FB-3: per-stream target branch + the SHIPPED_TO_BRANCH terminal state.
# See docs/private/STREAM_TARGET_BRANCH_PLAN.md.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0057_feedback'),
    ]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='target_branch',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AlterField(
            model_name='runsession',
            name='merge_state',
            field=models.CharField(
                choices=[
                    ('idle', 'Idle'),
                    ('syncing', 'Syncing'),
                    ('conflict', 'Conflict'),
                    ('shipping', 'Shipping'),
                    ('shipped', 'Shipped'),
                    ('shipped_to_branch', 'Shipped to branch'),
                ],
                default='idle',
                max_length=20,
            ),
        ),
    ]
