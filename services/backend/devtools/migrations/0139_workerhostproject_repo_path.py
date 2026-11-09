"""`WorkerHostProject.repo_path` and `WorkerHost.this_computer`: the desktop profile's
in-process box (`devtools/local_box.py`). Both carry a database default, so the release
still serving while a deploy migrates keeps inserting rows.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0138_project_model_access'),
    ]

    operations = [
        migrations.AddField(
            model_name='workerhostproject',
            name='repo_path',
            field=models.CharField(blank=True, db_default='', default='', max_length=1024),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='this_computer',
            field=models.BooleanField(db_default=False, default=False),
        ),
    ]
