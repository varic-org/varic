"""The desktop's per-hosted-workspace tag, landing-chat sync and the member team pass go: a
personal workspace is the desktop's own, and a team workspace lives on its server."""

import uuid

import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


def distinct_client_ids(apps, schema_editor):
    """Going back: the re-added column took ONE default for every row, and its unique pairs
    are re-added next. Each row gets its own id first."""
    for name in ('DevToolsConversation', 'DevToolsMessage'):
        model = apps.get_model('devtools', name)
        rows = list(model.objects.only('id'))
        for row in rows:
            row.client_id = uuid.uuid4()
        model.objects.bulk_update(rows, ['client_id'], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0203_project_drop_execution_mode'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name='agent',
            name='agent_name_unique_in_workspace',
        ),
        migrations.RemoveConstraint(
            model_name='agent',
            name='agent_name_unique_in_cloud_workspace',
        ),
        migrations.RemoveConstraint(
            model_name='devtoolsconversation',
            name='conv_owner_client_id',
        ),
        migrations.RemoveConstraint(
            model_name='devtoolsmessage',
            name='msg_conversation_client_id',
        ),
        migrations.RunPython(migrations.RunPython.noop, distinct_client_ids),
        migrations.RemoveConstraint(
            model_name='workspacecredential',
            name='one_credential_per_workspace',
        ),
        migrations.RemoveConstraint(
            model_name='workspacecredential',
            name='one_credential_per_cloud_workspace',
        ),
        migrations.RemoveConstraint(
            model_name='workspacemodeluse',
            name='one_model_use_per_workspace',
        ),
        migrations.RemoveConstraint(
            model_name='workspacemodeluse',
            name='one_model_use_per_cloud_workspace',
        ),
        migrations.RemoveIndex(
            model_name='llmproxyusage',
            name='llmusage_member_day',
        ),
        migrations.RemoveField(
            model_name='agent',
            name='cloud_workspace_id',
        ),
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='client_id',
        ),
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='cloud_id',
        ),
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='cloud_workspace_id',
        ),
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='pending_delete',
        ),
        migrations.RemoveField(
            model_name='devtoolsconversation',
            name='synced',
        ),
        migrations.RemoveField(
            model_name='devtoolsmessage',
            name='client_id',
        ),
        migrations.RemoveField(
            model_name='devtoolsmessage',
            name='cloud_message_id',
        ),
        migrations.RemoveField(
            model_name='devtoolsmessage',
            name='synced',
        ),
        migrations.RemoveField(
            model_name='devtoolsmessage',
            name='too_big',
        ),
        migrations.RemoveField(
            model_name='jobllmtoken',
            name='kind',
        ),
        migrations.RemoveField(
            model_name='jobllmtoken',
            name='user',
        ),
        migrations.RemoveField(
            model_name='project',
            name='cloud_workspace_id',
        ),
        migrations.RemoveField(
            model_name='workspacecredential',
            name='cloud_workspace_id',
        ),
        migrations.RemoveField(
            model_name='workspacecredential',
            name='harness',
        ),
        migrations.RemoveField(
            model_name='workspacemodeluse',
            name='cloud_workspace_id',
        ),
        migrations.AddConstraint(
            model_name='agent',
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower('name'),
                models.F('workspace'),
                name='agent_name_unique_in_workspace',
            ),
        ),
        migrations.AddConstraint(
            model_name='workspacecredential',
            constraint=models.UniqueConstraint(
                fields=('workspace',), name='one_credential_per_workspace'
            ),
        ),
        migrations.AddConstraint(
            model_name='workspacemodeluse',
            constraint=models.UniqueConstraint(
                fields=('workspace', 'provider', 'model'), name='one_model_use_per_workspace'
            ),
        ),
    ]
