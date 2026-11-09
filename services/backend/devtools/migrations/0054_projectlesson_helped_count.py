# Generated for verifier-grounded confidence (helped_count).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0053_intelligence_level_three_tiers'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectlesson',
            name='helped_count',
            field=models.PositiveIntegerField(default=0),
        ),
    ]
