"""FB-27/FB-30: a stream may work on a branch the user already owns.

Additive and defaulted — every existing stream keeps `user_owned_branch = False`, which is
byte-identical to today's behaviour (varic mints `runner/stream-<id>` and fast-forwards the
target onto it). Nothing here backfills: a pre-existing stream whose `base_branch` happens not
to match the `runner/stream-<id>` pattern (workflow coding-agent sessions use
`codeagent/<ticket>`) is deliberately left as False, because those branches are varic-minted
too — the flag records who OWNS the ref, not whether the name is conventional.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0090_chat_attachments'),
    ]

    operations = [
        migrations.AddField(
            model_name='runsession',
            name='user_owned_branch',
            field=models.BooleanField(default=False),
        ),
    ]
