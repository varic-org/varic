"""Copy workspace defaults that are one admin's private harness into team harnesses.

This step was part of 0190. There, its rows' deferred foreign-key checks were still pending
when Django built the new field's index in the same transaction, and Postgres refused
("cannot CREATE INDEX ... pending trigger events") on any database with rows to copy. On its
own it runs in a separate transaction. It is safe to run again where 0190 already ran it:
a default it rewrote is no longer an owner's harness, so it is not picked up twice.
"""

import uuid

from django.db import migrations

ROLES = (
    'name',
    'description',
    'worker_model',
    'review_model',
    'worker_effort',
    'review_effort',
    'premap_enabled',
    'arch_review_enabled',
    'agent_models',
)


def defaults_become_team_harnesses(apps, schema_editor):
    """A workspace's default that was one admin's private harness becomes a team harness of that
    workspace (a copy: the admin keeps theirs), so every stored default is a built-in or the
    team's own -- the only two the Varic server now allows."""
    from django.conf import settings

    # The desktop profile holds no team harness: its workspace row is this computer's own.
    if settings.BOX_RPC_TRANSPORT == 'inproc':
        return
    Workspace = apps.get_model('devtools', 'Workspace')
    Harness = apps.get_model('devtools', 'DevToolsHarness')
    for ws in Workspace.objects.filter(
        harness__is_builtin=False, harness__owner__isnull=False
    ).select_related('harness'):
        ws.harness = Harness.objects.create(
            id=uuid.uuid4().hex,
            workspace=ws,
            is_builtin=False,
            **{f: getattr(ws.harness, f) for f in ROLES},
        )
        ws.save(update_fields=['harness'])


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0199_merge_issue_keys_allow_digest'),
    ]

    operations = [
        migrations.RunPython(defaults_become_team_harnesses, migrations.RunPython.noop),
    ]
