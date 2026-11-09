# Streams epic — Sprint 2 merge-queue state on the Stream (RunSession).
# See docs/private/STREAMS_PLAN.md. Additive + defaulted — existing rows get merge_state='idle'.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0047_streams_schema'),
    ]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='merge_state',
            field=models.CharField(
                choices=[
                    ('idle', 'Idle'),
                    ('syncing', 'Syncing'),
                    ('conflict', 'Conflict'),
                    ('shipping', 'Shipping'),
                    ('shipped', 'Shipped'),
                ],
                default='idle',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='runsession',
            name='behind_count',
            field=models.IntegerField(default=0),
        ),
        migrations.AddField(
            model_name='runsession',
            name='last_main_sha',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='runsession',
            name='conflict_detail',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='runsession',
            name='conflict_options',
            field=models.JSONField(default=list),
        ),
        migrations.AddField(
            model_name='runsession',
            name='conflict_choice',
            field=models.CharField(blank=True, default='', max_length=300),
        ),
        migrations.AddField(
            model_name='runsession',
            name='merge_lease_expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
