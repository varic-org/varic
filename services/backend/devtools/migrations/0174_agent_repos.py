from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0173_endpoint_check_run_workspace'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='repos',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
