from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0192_project_branch_from_confirmed'),
    ]

    operations = [
        migrations.AddField(
            model_name='runjob',
            name='delivery_failure_kind',
            field=models.CharField(blank=True, default='', max_length=32),
        ),
        migrations.AddField(
            model_name='runjob',
            name='delivery_server_text',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='runjob',
            name='delivery_tried_name',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AddField(
            model_name='runsession',
            name='deliver_as',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AddField(
            model_name='runsession',
            name='deliver_as_template',
            field=models.TextField(blank=True, default=''),
        ),
    ]
