from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0180_mark_general_agent'),
    ]

    operations = [
        migrations.AlterField(
            model_name='hostwork',
            name='kind',
            field=models.CharField(
                choices=[
                    ('setup', 'Work out how to run this project'),
                    ('tickets', 'Work the queued tickets'),
                    ('rulebook_scan', "Learn this repo's conventions"),
                    ('clone', 'Copy the code onto a worker'),
                    ('purge', 'Remove the code from a worker'),
                    ('agents', 'Run an agent turn'),
                    ('check', "Run a job's check script"),
                ],
                default='setup',
                max_length=20,
            ),
        ),
    ]
