from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0190_harness_workspace'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='setup_model',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AddField(
            model_name='hostwork',
            name='live_status',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
