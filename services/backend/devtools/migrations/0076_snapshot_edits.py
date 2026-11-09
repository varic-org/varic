# Interactive change-mock on web/cloud (R39 port): the per-screen stacked patch-op
# store, mirroring the orchestrator's snapshot_edits.json ({screen: [ops]}). Lives on
# the twin row so a new twin promotion resets it (ops die on rescan — v1 policy).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0075_quick_fix_harness'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsdesigntwin',
            name='snapshot_edits',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
