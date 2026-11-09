"""Assets stop depending on the build that references them.

Upload comes FIRST now: bytes are stored and NAMED by the server, and the packet carries
names that are already real. So `build` and `project` — both only knowable after the packet
lands — become nullable, and `owner` (the uploader) becomes the authorization anchor the
build used to be.

THREE STEPS FOR `owner`, not one: it is NOT NULL, and every existing row predates it. Add
it nullable, backfill from the build's creator (every existing asset has a build — that was
the old invariant), then tighten. A single non-null AddField would need a default, and the
only honest default for "who uploaded this" is the truth already in the row.

The old `(build, asset_id)` unique constraint goes: a client-minted id scoped to a build is
replaced by a server-minted id unique on its own, which is what makes a name in a packet
proof that the bytes exist.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def backfill_owner(apps, schema_editor):
    ExtensionAsset = apps.get_model('devtools', 'ExtensionAsset')
    for asset in ExtensionAsset.objects.select_related('build').iterator():
        created_by_id = getattr(asset.build, 'created_by_id', None)
        if created_by_id is not None:
            ExtensionAsset.objects.filter(pk=asset.pk).update(owner_id=created_by_id)


def drop_ownerless(apps, schema_editor):
    """A row whose build had no creator cannot be attributed, and an unattributable asset
    is exactly what the sweeper exists to remove. Delete rather than invent an owner."""
    ExtensionAsset = apps.get_model('devtools', 'ExtensionAsset')
    ExtensionAsset.objects.filter(owner__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('devtools', '0105_private_origin_scope'),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='extensionasset', name='one_extension_asset_per_build'
        ),
        migrations.AlterField(
            model_name='extensionasset',
            name='build',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='assets',
                to='devtools.extensionbuild',
            ),
        ),
        migrations.AlterField(
            model_name='extensionasset',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='extension_assets',
                to='devtools.project',
            ),
        ),
        migrations.AddField(
            model_name='extensionasset',
            name='owner',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='extension_assets',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(backfill_owner, migrations.RunPython.noop),
        migrations.RunPython(drop_ownerless, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='extensionasset',
            name='owner',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='extension_assets',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name='extensionasset',
            name='asset_id',
            field=models.CharField(max_length=128, unique=True),
        ),
        migrations.AddIndex(
            model_name='extensionasset',
            index=models.Index(
                fields=['build', 'created_at'], name='ext_asset_unclaimed_idx'
            ),
        ),
    ]
