from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0132_workspace_runs_on_held'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='hostwork',
            name='one_active_unit_per_project_kind',
        ),
        migrations.AddConstraint(
            model_name='hostwork',
            constraint=models.UniqueConstraint(
                condition=models.Q(('state__in', ['queued', 'running']))
                & ~models.Q(('kind__in', ['clone', 'purge'])),
                fields=('project', 'kind'),
                name='one_active_unit_per_project_kind',
            ),
        ),
        migrations.AddConstraint(
            model_name='hostwork',
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ('kind__in', ['clone', 'purge']), ('state__in', ['queued', 'running'])
                ),
                fields=('project', 'kind', 'pinned_to'),
                name='one_active_move_unit_per_project_box',
            ),
        ),
    ]
