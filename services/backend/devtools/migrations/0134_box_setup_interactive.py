from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0133_move_units_per_box'),
    ]

    operations = [
        migrations.AddField(
            model_name='hostwork',
            name='params',
            field=models.JSONField(blank=True, default=dict),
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
                ],
                default='idle',
                max_length=16,
            ),
        ),
    ]
