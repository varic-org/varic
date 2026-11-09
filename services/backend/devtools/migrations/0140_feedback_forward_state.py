"""`Feedback.forward_state`: whether a row written by the desktop app has reached the hosted
server (`devtools/feedback_forward.py`). It carries a database default, so the release
still serving while a deploy migrates keeps inserting rows.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0139_workerhostproject_repo_path'),
    ]

    operations = [
        migrations.AddField(
            model_name='feedback',
            name='forward_state',
            field=models.CharField(blank=True, db_default='', default='', max_length=10),
        ),
    ]
