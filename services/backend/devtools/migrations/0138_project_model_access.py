"""`Project.model_access`: how a project pays for Claude, stored instead of derived.

The backfill writes what the old rule (`local => subscription`) gave every existing row, so
the runner's credential fetch answers the same bytes for them after this as before it.

The column carries a DATABASE default: the deploy runs this before the new code is up, and
the release still serving inserts projects without naming the column.
"""

from django.db import migrations, models


def keep_the_derived_value(apps, schema_editor):
    apps.get_model('devtools', 'Project').objects.filter(execution_mode='local').update(
        model_access='subscription'
    )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0137_delete_fleet'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='model_access',
            field=models.CharField(
                choices=[('api_key', 'API key'), ('subscription', 'Claude subscription')],
                db_default='api_key',
                default='api_key',
                max_length=12,
            ),
        ),
        migrations.RunPython(keep_the_derived_value, migrations.RunPython.noop),
    ]
