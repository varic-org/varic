from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0123_attachment_storage_key'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_state',
            field=models.CharField(
                choices=[
                    ('idle', 'Idle'),
                    ('running', 'Running'),
                    ('done', 'Done'),
                    ('failed', 'Failed'),
                ],
                default='idle',
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_origin',
            field=models.CharField(blank=True, default='', max_length=16),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_started_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_ended_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_reason',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_blocked',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_detail',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='run_lease_expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
