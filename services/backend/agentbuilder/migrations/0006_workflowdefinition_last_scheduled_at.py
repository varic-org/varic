from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0005_connection'),
    ]

    operations = [
        migrations.AddField(
            model_name='workflowdefinition',
            name='last_scheduled_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
