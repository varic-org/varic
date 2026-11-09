from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0010_devtoolsconversation_model'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='is_deleted',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='devtoolsconversation',
            name='deleted_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
