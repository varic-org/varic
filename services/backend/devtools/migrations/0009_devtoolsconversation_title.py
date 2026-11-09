from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0008_expand_devtoolsextractedticket'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='title',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
    ]
