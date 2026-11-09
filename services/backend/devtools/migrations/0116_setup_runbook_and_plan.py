"""Setup v2's artifacts on the cloud row.

Additive and safe on a populated table: a TextField with a default and a JSONField with a
default, no data migration and no backfill. Rows captured under v1 keep their `recipe` and
answer '' / {} here, which is exactly what "this project has no v2 setup yet" should look like.

The v1 `recipe` column is deliberately NOT dropped. Its planner is gone, but rows that carry
one are the only record of how those projects ran, and a column drop is the one migration that
cannot be undone by re-running anything.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0115_project_setup_enabled')]

    operations = [
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='runbook',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='projectsetuprecipe',
            name='plan',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
