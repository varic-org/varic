"""A chat belongs to its workspace; a project is optional; private until its author shares it.

- `DevToolsConversation.workspace` (NOT NULL), filled from the project's workspace. A project
  still without one falls back to its owner's oldest active workspace, else a personal one is
  made the way migration 0079 made them -- an upgrade never fails and never drops a chat.
- `DevToolsConversation.project` and `DevToolsAttachment.project` become nullable: the
  workspace AI Chat has no project.
- `visibility`: every existing chat stays `private` to its `owner` (decisions #4).

Reversing deletes the chats with no project first (the old schema cannot hold them), so the
desktop upgrade gate can roll back over a database holding a project and come forward again.
"""

import django.db.models.deletion
from django.db import migrations, models


def _personal_workspace(apps, user_id):
    Workspace = apps.get_model('devtools', 'Workspace')
    Membership = apps.get_model('devtools', 'WorkspaceMembership')
    mine = (
        Membership.objects.filter(user_id=user_id, status='active')
        .order_by('id')
        .values_list('workspace_id', flat=True)
        .first()
    )
    if mine:
        return mine
    user = apps.get_model('auth', 'User').objects.get(pk=user_id)
    slug = f'ws-{user_id}'
    while Workspace.objects.filter(slug=slug).exists():
        slug = f'{slug}-c'
    ws = Workspace.objects.create(
        name=f"{user.username}'s workspace"[:120], slug=slug[:40], created_by_id=user_id
    )
    Membership.objects.create(workspace=ws, user_id=user_id, role='owner', status='active')
    return ws.pk


def fill_workspace(apps, schema_editor):
    Conversation = apps.get_model('devtools', 'DevToolsConversation')
    Project = apps.get_model('devtools', 'Project')
    for project in Project.objects.filter(conversations__isnull=False).distinct():
        ws_id = project.workspace_id or _personal_workspace(apps, project.owner_id)
        Conversation.objects.filter(project=project).update(workspace_id=ws_id)


def drop_projectless(apps, schema_editor):
    apps.get_model('devtools', 'DevToolsConversation').objects.filter(project=None).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0165_workspace_keys'),
    ]

    operations = [
        migrations.AddField(
            model_name='devtoolsconversation',
            name='workspace',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='conversations',
                to='devtools.workspace',
            ),
        ),
        migrations.AddField(
            model_name='devtoolsconversation',
            name='visibility',
            field=models.CharField(
                choices=[('private', 'private'), ('shared', 'shared')],
                default='private',
                max_length=8,
            ),
        ),
        migrations.RunPython(fill_workspace, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='workspace',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='conversations',
                to='devtools.workspace',
            ),
        ),
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='conversations',
                to='devtools.project',
            ),
        ),
        migrations.AlterField(
            model_name='devtoolsattachment',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='attachments',
                to='devtools.project',
            ),
        ),
        migrations.AddIndex(
            model_name='devtoolsconversation',
            index=models.Index(
                fields=['workspace', 'owner', '-created_at'],
                name='conv_ws_owner_created',
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_projectless),
    ]
