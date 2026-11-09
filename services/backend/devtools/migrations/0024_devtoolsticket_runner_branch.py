from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0023_devtoolsconversation_selected_vertical'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsticket',
            name='runner_branch',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
    ]
