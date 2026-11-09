from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0009_devtoolsconversation_title'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='model',
            field=models.CharField(blank=True, default='claude-haiku-4-5-20251001', max_length=100),
        ),
    ]
