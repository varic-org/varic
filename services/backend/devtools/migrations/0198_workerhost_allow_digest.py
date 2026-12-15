from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0197_workerhost_public_ip'),
    ]

    operations = [
        migrations.AddField(
            model_name='workerhost',
            name='allow_digest',
            field=models.CharField(blank=True, max_length=16, null=True),
        ),
    ]
