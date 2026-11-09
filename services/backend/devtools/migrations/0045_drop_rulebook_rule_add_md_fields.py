# Generated migration for GE-148

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0044_runjob_log_storage'),
    ]

    operations = [
        migrations.DeleteModel(
            name='RulebookRule',
        ),
        migrations.AddField(
            model_name='projectrulebook',
            name='system_md',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='projectrulebook',
            name='user_md',
            field=models.TextField(blank=True, default=''),
        ),
    ]
