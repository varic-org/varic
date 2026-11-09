from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0003_devtools_conversation_message'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsticket',
            name='conversation_id',
            field=models.CharField(blank=True, max_length=36, null=True),
        ),
    ]
