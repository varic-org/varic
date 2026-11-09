"""Rename the `ProjectKnowledge.provenance` value to 'maintainer'.

A VALUE rename, not a shape change: the column, its type, its length and its nullability
are all unchanged, so there is no `AlterField` here and no DDL runs. Django applies a
`CharField` default in Python rather than as a database default, so the model's new
default governs every row written from here on by itself.

What that leaves — and the only reason this file exists — is rows an older build already
wrote, which still carry the retired string. Those are updated in place. The update is
scoped to the old value, so it is idempotent and cannot touch a 'drafted:<source>' row
(the v2 provenance shape).

The reverse is symmetric, so the migration is reversible rather than one-way: a rollback
to a build that still reads the old value finds its own rows intact.
"""

from django.db import migrations

OLD, NEW = 'founder', 'maintainer'


def _rename(apps, schema_editor, old, new):
    ProjectKnowledge = apps.get_model('devtools', 'ProjectKnowledge')
    ProjectKnowledge.objects.filter(provenance=old).update(provenance=new)


def forwards(apps, schema_editor):
    _rename(apps, schema_editor, OLD, NEW)


def backwards(apps, schema_editor):
    _rename(apps, schema_editor, NEW, OLD)


class Migration(migrations.Migration):
    dependencies = [('devtools', '0117_drop_preview')]

    operations = [migrations.RunPython(forwards, backwards)]
