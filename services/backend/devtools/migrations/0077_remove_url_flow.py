# Cage-only preview (docs/private/CAGE_DEFAULT_PLAN.md, decided 2026-07-25): the hosted-URL
# extraction flow is REMOVED — cloud extraction boots the connected repo in the cage,
# exactly like the desktop app. Drops the URL trio: the project's preview_url setting,
# the extraction row's target url, and the twin's source_url provenance (commit-based
# staleness via source_commit is the Slice-E replacement).

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0076_snapshot_edits'),
    ]

    operations = [
        migrations.RemoveField(model_name='project', name='preview_url'),
        migrations.RemoveField(model_name='devtoolstwinextraction', name='url'),
        migrations.RemoveField(model_name='devtoolsdesigntwin', name='source_url'),
    ]
