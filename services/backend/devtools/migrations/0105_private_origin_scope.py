"""Private origins become per-scope; public ones keep the global unique (D-A3 phase 2).

`unique(origin)` was global, deliberately — origin→project is an authorization boundary.
For `http://localhost:3000` that was a permanent platform-wide denial: the first
workspace to claim the most obvious dev-time origin owned it for every customer forever.
This splits the regime: `is_private` (computed from the host) selects between a global
unique on public origins and a per-`scope_key` unique on private ones.

ORDER MATTERS INSIDE: fields first, then the backfill, then the unique swap, then the
conditional constraints — which add cleanly because global uniqueness held until now.

THE BACKFILL RECOMPUTES is_private FROM THE STORED HOST rather than assuming False:
rows created directly in the admin were always able to hold a private name
(the refusal was a claim-time gate only), and a
private row left is_private=False would sit under the GLOBAL unique, squatting the name
it was supposed to stop squatting.

The predicate is INLINED, frozen at what `urlguard.is_private_host` said on the day this
ran — a migration that imports live app code re-runs differently after the code drifts.
"""

import ipaddress

from django.db import migrations, models

# Frozen copy of devtools.urlguard.PRIVATE_SUFFIXES / is_private_host as of 0105.
_PRIVATE_SUFFIXES = (
    '.localhost',
    '.local',
    '.internal',
    '.test',
    '.example',
    '.invalid',
    '.localdomain',
    '.home.arpa',
)


def _is_private_host(host):
    host = (host or '').lower()
    if host == 'localhost' or host.endswith(_PRIVATE_SUFFIXES):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return '.' not in host
    return False


def backfill_scope(apps, schema_editor):
    from urllib.parse import urlsplit

    ProjectSiteOrigin = apps.get_model('devtools', 'ProjectSiteOrigin')
    rows = ProjectSiteOrigin.objects.select_related('project').all()
    for row in rows.iterator():
        workspace_id = row.project.workspace_id
        row.scope_key = f'w{workspace_id}' if workspace_id else f'u{row.project.owner_id}'
        row.is_private = _is_private_host(urlsplit(row.origin).hostname or '')
        row.save(update_fields=['scope_key', 'is_private'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0104_extension_reaper_beat')]

    operations = [
        migrations.AddField(
            model_name='projectsiteorigin',
            name='is_private',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='projectsiteorigin',
            name='scope_key',
            field=models.CharField(default='', max_length=64),
            preserve_default=False,
        ),
        migrations.RunPython(backfill_scope, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='projectsiteorigin',
            name='origin',
            field=models.CharField(db_index=True, max_length=500),
        ),
        migrations.AddConstraint(
            model_name='projectsiteorigin',
            constraint=models.UniqueConstraint(
                condition=models.Q(('is_private', False)),
                fields=('origin',),
                name='unique_public_origin',
            ),
        ),
        migrations.AddConstraint(
            model_name='projectsiteorigin',
            constraint=models.UniqueConstraint(
                condition=models.Q(('is_private', True)),
                fields=('scope_key', 'origin'),
                name='unique_private_origin_per_scope',
            ),
        ),
    ]
