"""The credential columns retire (`docs/private/GITHUB_IDENTITY_PLAN.md` Phase 2, Step 7).

Both secrets now live on `agentbuilder.Connection` and NOTHING reads these columns: the
legacy rung came out of `devtools/credresolve/store.py`, the model properties are gone, and
both writers (`PUT /credentials/`, project create) put the secret on the connection directly.
`devtools.tests.test_no_direct_credential_reads` is what keeps that true.

**No backfill runs before this, and that is a decision rather than an omission.** The
sequencing this migration was gated behind assumed production data worth migrating; there
is none. `adopt_credentials_into_connections` is
deleted in the same change for the same reason — a backfill nobody will run is a command
that reads as a safety net and is not one.

The VALIDATION STAMPS go with them, for the same reason and in the same step: they describe
a secret, `credentials_core.provenance` already carries them in the acting connection's
`public_config`, and a gate that read "is set" off one record and "was validated" off
another is the two-store defect wearing a different hat. Nothing reads these four either —
`core_credentials._validation_state` asks the connection.

The ROW survives. It still carries `app_env` and `provider_keys`, which are different
features with their own screens.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('devtools', '0109_origin_scoped_to_workspace')]

    operations = [
        migrations.RemoveField(model_name='projectcredential', name='github_token_enc'),
        migrations.RemoveField(model_name='projectcredential', name='anthropic_key_enc'),
        migrations.RemoveField(model_name='projectcredential', name='github_validated_at'),
        migrations.RemoveField(model_name='projectcredential', name='github_token_scopes'),
        migrations.RemoveField(model_name='projectcredential', name='anthropic_validated_at'),
        migrations.RemoveField(model_name='projectcredential', name='last_validation_error'),
    ]
