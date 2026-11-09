from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0025_add_run_model'),
    ]

    operations = [
        migrations.AddField(
            model_name='runjob',
            name='lease_expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='runjob',
            name='heartbeat_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
