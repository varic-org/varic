from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0027_add_reaper_schedule'),
    ]

    operations = [
        migrations.AlterField(
            model_name='devtoolsticket',
            name='status',
            field=models.CharField(
                max_length=20,
                choices=[
                    ('ready', 'Ready'),
                    ('queued', 'Queued'),
                    ('in_progress', 'In Progress'),
                    ('done', 'Done'),
                    ('blocked', 'Blocked'),
                ],
                default='ready',
            ),
        ),
    ]
