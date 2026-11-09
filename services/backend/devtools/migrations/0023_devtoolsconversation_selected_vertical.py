from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0022_runnertoken_project_fk'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='selected_vertical',
            field=models.ForeignKey(
                null=True,
                blank=True,
                on_delete=models.deletion.SET_NULL,
                related_name='conversations_as_vertical',
                to='devtools.devtoolsagent',
            ),
        ),
    ]
