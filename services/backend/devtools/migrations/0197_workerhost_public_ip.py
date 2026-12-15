from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0196_agent_usage_priced_by_vendor'),
    ]

    operations = [
        migrations.AddField(
            model_name='workerhost',
            name='observed_ip',
            field=models.GenericIPAddressField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='configured_public_ip',
            field=models.GenericIPAddressField(blank=True, null=True),
        ),
    ]
