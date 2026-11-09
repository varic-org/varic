"""A landing chat and its messages get their client id at birth (`chat_sync`), not on the
first listing: two listings at once gave one row two ids and hosted two copies. Rows made
before this get theirs here. `synced` on a conversation: hosted holds its title and pin.
"""

import uuid

from django.db import migrations, models


def forwards(apps, schema_editor):
    for name in ('DevToolsConversation', 'DevToolsMessage'):
        model = apps.get_model('devtools', name)
        rows = list(model.objects.filter(client_id__isnull=True).only('id'))
        for row in rows:
            row.client_id = uuid.uuid4()
        model.objects.bulk_update(rows, ['client_id'], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0174_agent_repos'),
    ]

    operations = [
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='client_id',
            field=models.UUIDField(blank=True, db_index=True, default=uuid.uuid4, null=True),
        ),
        migrations.AlterField(
            model_name='devtoolsmessage',
            name='client_id',
            field=models.UUIDField(blank=True, default=uuid.uuid4, null=True),
        ),
        migrations.AddField(
            model_name='devtoolsconversation',
            name='synced',
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
