from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0209_workstream_shipped')]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='pr_url',
            field=models.CharField(blank=True, default='', max_length=500),
        ),
        migrations.AddField(
            model_name='runsession',
            name='build_changes',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name='runsession',
            name='build_error',
            field=models.CharField(blank=True, default='', max_length=500),
        ),
    ]
