import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0019_add_project_fk'),
    ]

    operations = [
        migrations.AlterField(
            model_name='devtoolsagent',
            name='project',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='agents', to='devtools.project'),
        ),
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='project',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='conversations', to='devtools.project'),
        ),
        migrations.AlterField(
            model_name='devtoolsticket',
            name='project',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='tickets', to='devtools.project'),
        ),
        migrations.AlterField(
            model_name='runjob',
            name='project',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='run_jobs', to='devtools.project'),
        ),
    ]
