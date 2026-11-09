from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0131_host_work_pinned_to'),
    ]

    operations = [
        migrations.AlterField(
            model_name='workspace',
            name='runs_on',
            field=models.CharField(
                choices=[
                    ('fleet', 'The shared fleet'),
                    ('box', "The workspace's own boxes"),
                    ('held', 'The shared fleet, held there by an operator'),
                ],
                default='fleet',
                max_length=8,
            ),
        ),
    ]
