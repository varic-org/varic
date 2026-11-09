from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0135_install_token_reuse'),
    ]

    operations = [
        migrations.AddField(
            model_name='hostwork',
            name='inbox',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='hostwork',
            name='inbox_acked',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterField(
            model_name='projectsetuprecipe',
            name='run_state',
            field=models.CharField(
                choices=[
                    ('idle', 'Idle'),
                    ('running', 'Running'),
                    ('done', 'Done'),
                    ('failed', 'Failed'),
                    ('stopped', 'Stopped'),
                    ('paused', 'Paused'),
                ],
                default='idle',
                max_length=16,
            ),
        ),
    ]
