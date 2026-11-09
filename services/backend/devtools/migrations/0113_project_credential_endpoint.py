"""Where a cloud project keeps the model server it connected.

One encrypted blob — {base_url, auth_token, models} — rather than a plain URL column beside
an encrypted key, because the address is not reliably the non-secret half: a pasted
`https://user:tok@box/v1` puts a credential inside it. Nullable and defaulted to absent, so
this applies to a populated database with no backfill: no project has a server until someone
connects one.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0112_github_account_multi')]

    operations = [
        migrations.AddField(
            model_name='projectcredential',
            name='endpoint_enc',
            field=models.BinaryField(blank=True, null=True),
        ),
    ]
