import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0177_workspace_isolation'),
    ]

    operations = [
        migrations.AddField(
            model_name='workspacecredential',
            name='harness',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to='devtools.devtoolsharness',
            ),
        ),
    ]
