# The per-mark LEDGER (EVIDENCE_THROUGH_PLAN §4): ExtensionVerdict rows are created at
# queue time as 'pending' and settled by the coding run's reported results. New Decision
# states are ADDED and the old ones KEPT — historical rows stay valid; renaming the model
# and dropping the resolver-era evidence columns is deferred on purpose (they are an
# unwritten historical corpus, not live schema).

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0101_site_origin_branch_follows_project'),
    ]

    operations = [
        migrations.AlterField(
            model_name='extensionverdict',
            name='decision',
            field=models.CharField(
                choices=[
                    ('pending', 'Queued — the coding run has not reported yet'),
                    ('placed', 'Placed — a commit carries this mark'),
                    ('could_not_place', 'Could not place'),
                    ('no_outcome', 'No outcome reported'),
                    ('applied', 'Applied'),
                    ('applied_flagged', 'Applied with a check-me note'),
                    ('asked', 'Asked the designer'),
                    ('skipped', 'Skipped'),
                ],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='extensionverdict',
            name='outcome_reason',
            field=models.TextField(blank=True, default=''),
        ),
        migrations.AddField(
            model_name='extensionverdict',
            name='commit_sha',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
    ]
