from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('agentbuilder', '0025_workspace_isolation'),
    ]

    operations = [
        migrations.AddField(
            model_name='connection',
            name='listened_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='connection',
            name='listen_error',
            field=models.CharField(blank=True, default='', max_length=300),
        ),
    ]
