from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0157_agent_memory_entries'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='memory_pending',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
