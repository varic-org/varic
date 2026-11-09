from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0012_devtoolsmessage_highlighted'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='pinned',
            field=models.BooleanField(default=False),
        ),
    ]
