from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0011_devtoolsconversation_soft_delete'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsmessage',
            name='highlighted',
            field=models.BooleanField(default=False),
        ),
    ]
