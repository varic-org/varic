"""Two sessions must never share one varic-minted branch, and a discarded name stays taken.

`RetiredBranch` is the tombstone `discard_stream` writes before it drops the row: the git
ref outlives the RunSession — it is still on the remote, frequently with an open pull
request — so without it the collision refusal forgets every name varic ever minted for a
stream somebody discarded.

The unique constraint is what makes losing the mint's read-then-write race a 500 instead of
silent commit loss. It is PARTIAL on two conditions and both are load-bearing; the model's
Meta carries the reasoning. `_dedupe_minted_branches` runs first because a constraint that
cannot be applied is a failed deploy rather than a guarantee: it is a no-op on data where
the invariant already holds (every legacy name is keyed by a row id — `runner/stream-<id>`,
`runner/run-<id>`, `codeagent/wf-<run>-<seq>`), and where it does not, the rows involved are
ALREADY the bug this migration exists to stop.

Also the merge point for the two 0107 leaves this branch inherited.
"""

from django.db import migrations, models


def _dedupe_minted_branches(apps, schema_editor):
    """Make room for the constraint: keep the OLDEST session on each colliding name.

    Newer duplicates are re-stamped `<name>-s<id>`, which is unique by construction and is
    the same shape the mint's own collision suffix produces. Only varic-minted, non-blank
    names are touched — the two conditions the constraint itself carries.
    """
    RunSession = apps.get_model('devtools', 'RunSession')
    seen = set()
    for session in (
        RunSession.objects.filter(user_owned_branch=False)
        .exclude(base_branch='')
        .order_by('project_id', 'base_branch', 'id')
        .only('id', 'project_id', 'base_branch')
        .iterator()
    ):
        key = (session.project_id, session.base_branch)
        if key not in seen:
            seen.add(key)
            continue
        session.base_branch = f'{session.base_branch}-s{session.id}'[:200]
        session.save(update_fields=['base_branch'])


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0107_branch_adoption'),
        ('devtools', '0107_unclaimed_asset_sweeper_beat'),
    ]

    operations = [
        migrations.CreateModel(
            name='RetiredBranch',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=200)),
                (
                    'project',
                    models.ForeignKey(
                        on_delete=models.deletion.CASCADE,
                        related_name='retired_branches',
                        to='devtools.project',
                    ),
                ),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.AddConstraint(
            model_name='retiredbranch',
            constraint=models.UniqueConstraint(
                fields=('project', 'name'), name='devtools_retiredbranch_unique_per_project'
            ),
        ),
        migrations.RunPython(_dedupe_minted_branches, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='runsession',
            constraint=models.UniqueConstraint(
                condition=models.Q(('user_owned_branch', False), models.Q(('base_branch', ''), _negated=True)),
                fields=('project', 'base_branch'),
                name='devtools_runsession_unique_minted_branch',
            ),
        ),
    ]
