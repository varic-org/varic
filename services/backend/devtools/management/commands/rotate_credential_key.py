"""Re-encrypt every stored secret with the current primary encryption key.

Enables no-downtime key rotation. Procedure:
  1. Generate a new Fernet key.
  2. Prepend it to CREDENTIAL_ENCRYPTION_KEY (new primary first), KEEPING the old
     key in the comma-separated list so existing rows still decrypt.
  3. Run `python manage.py rotate_credential_key` — re-encrypts every row with the
     new primary (decrypting via whichever old key still works).
  4. Once it completes, drop the old key from CREDENTIAL_ENCRYPTION_KEY.

Step 4 is the dangerous one, and it is why this command must cover EVERY table that
holds Fernet material. It used to cover two columns of one model:
`ProjectCredential.github_token_enc` and `.anthropic_key_enc`. It silently skipped
`app_env_enc`, `provider_keys_enc` and — the one that matters most — every
`agentbuilder.Connection.secret_config_enc`, which holds the Integrations GitHub
token and Anthropic key. Those two `ProjectCredential` columns have since been
dropped (both secrets live on the connection now), so the row it rotates is the
app-env and the non-Anthropic vendor keys; `secret_config_enc` is where the
identities are.

`Connection.secret_config` SWALLOWS a decryption failure and returns `{}`
(`agentbuilder/models_config.py`). So a row this command skipped did not merely stay
on the old key; after step 4 it decrypted to an empty dict with **no error anywhere**
— a silent total credential loss that reads, downstream, as "the user never
configured it". A missed table here is unrecoverable, so this command rotates by
enumerating the encrypted COLUMNS, and a new one is a one-line addition below.

Undecryptable rows are reported by id and fail the run rather than being skipped:
a row no configured key can read is already damaged, and rotating around it hides
that until the last key holding it is dropped.

Idempotent: re-running with the same primary key is a harmless no-op re-encrypt.
Never logs plaintext — only row counts and primary keys.
"""

from cryptography.fernet import InvalidToken
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from devtools import crypto
from devtools.models import ProjectCredential, WorkspaceCredential


def _targets():
    """(label, queryset, [encrypted field names]) for every table holding Fernet material.

    Imported lazily: `agentbuilder` imports `devtools` freely, so a module-level import
    here would close the loop. Every other devtools → agentbuilder reference in the tree
    is function-local for the same reason.
    """
    from agentbuilder.models import Connection

    return [
        (
            'credential',
            ProjectCredential.objects.all(),
            ['app_env_enc', 'provider_keys_enc', 'endpoint_enc', 'chatgpt_auth_enc'],
        ),
        ('connection', Connection.objects.all(), ['secret_config_enc']),
        (
            'workspace',
            WorkspaceCredential.objects.all(),
            ['provider_keys_enc', 'endpoint_enc', 'chatgpt_auth_enc'],
        ),
    ]


class Command(BaseCommand):
    help = 'Re-encrypt every stored credential secret with the current primary key (key rotation).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report how many rows would be re-encrypted without writing.',
        )

    def handle(self, *args, **options):
        if options['dry_run']:
            for label, qs, fields in _targets():
                with_secrets = sum(1 for r in qs if any(getattr(r, f) for f in fields))
                self.stdout.write(
                    f'[dry-run] {qs.count()} {label} row(s); {with_secrets} carry secrets '
                    f'and would be re-encrypted with the current primary key.'
                )
            return

        counts = {}
        damaged = []

        with transaction.atomic():
            for label, qs, fields in _targets():
                rotated = 0
                for row in qs.select_for_update():
                    changed = []
                    for field in fields:
                        blob = getattr(row, field)
                        if not blob:
                            continue
                        try:
                            setattr(row, field, crypto.rotate(blob))
                        except InvalidToken:
                            damaged.append(f'{label} {row.pk}.{field}')
                            continue
                        changed.append(field)
                    if changed:
                        row.save(update_fields=changed)
                        rotated += 1
                counts[label] = (rotated, qs.count())

            if damaged:
                # Inside the atomic block on purpose: a partial rotation is worse than
                # none, because the operator's next step is to drop a key that some rows
                # still depend on.
                raise CommandError(
                    'No key in CREDENTIAL_ENCRYPTION_KEY can decrypt '
                    f'{len(damaged)} secret(s); nothing was written. '
                    'Restore the missing key, or clear these rows so their owners re-enter '
                    f'them: {", ".join(damaged[:20])}'
                    + (f' … and {len(damaged) - 20} more' if len(damaged) > 20 else '')
                )

        self.stdout.write(
            self.style.SUCCESS(
                'Re-encrypted with the current primary key: '
                + ', '.join(f'{r} of {t} {label} row(s)' for label, (r, t) in counts.items())
                + '.'
            )
        )
