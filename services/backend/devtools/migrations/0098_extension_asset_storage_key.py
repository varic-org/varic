# Extension crop bytes move OUT of Postgres and onto a volume (docs/CHROME_EXTENSION_
# ARCHITECTURE.md §5.5). `ExtensionAsset.data` (bytea) is dropped and replaced by
# `storage_key`, a short RELATIVE path into `devtools/extension/asset_store.py`'s single
# root constant — never bytes, never an absolute path, so the same string is an S3 object
# key on the day this moves to object storage.
#
# WHAT HAPPENS TO EXISTING ROWS: their bytes are DELETED and their `storage_key` is ''.
# There is no data migration and that is deliberate — the `ExtensionAsset` table was
# created three commits ago by 0097 on this same unmerged branch, has never been deployed
# anywhere, and holds exactly one row: a test crop uploaded by hand while building the
# route. A row with an empty key reads as an asset whose file is absent, which the GET
# route answers with a 404 (R190: an undelivered crop is an ABSENT crop, everywhere) and
# which the client fixes by re-uploading — the upload is idempotent on (build, asset_id).
# If this table had ever carried real customer pixels, this migration would instead be
# additive (add the column, backfill by streaming each row's bytea to the volume, drop
# `data` in a LATER migration once the backfill was verified) — do NOT copy this shape
# onto a table with data worth keeping.
#
# DEPLOY ORDER: the volume must be MOUNTED on every service that reads or writes assets
# (backend, celery, celery-beat, preview-worker in docker-compose.yml and
# docker-compose.prod.yml) before this ships. Applied without the mount, uploads write into
# the container's ephemeral filesystem and the crops vanish on the next restart.
#
# NOT runner-relevant (CLAUDE.md sync rule): nothing here is read by the runner claim path.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0097_extension_asset'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='extensionasset',
            name='data',
        ),
        migrations.AddField(
            model_name='extensionasset',
            name='storage_key',
            field=models.CharField(blank=True, default='', max_length=400),
        ),
    ]
