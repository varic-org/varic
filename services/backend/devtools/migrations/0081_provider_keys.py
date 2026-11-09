"""Per-provider API keys on ProjectCredential (QM_SLICE_8 / MULTI_RUNTIME Phase 5).

Additive only: one nullable BinaryField holding an encrypted JSON {provider: key}
for providers beyond Anthropic. Anthropic keeps `anthropic_key_enc` for now — the
merged read view lives on the model, so nothing has to be backfilled here and no
existing credential is touched. Consolidating Anthropic into the blob is a later,
separate migration.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0080_workspace_invites_and_suspend'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectcredential',
            name='provider_keys_enc',
            field=models.BinaryField(blank=True, null=True),
        ),
    ]
