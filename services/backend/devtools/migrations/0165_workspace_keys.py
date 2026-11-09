"""Model keys move to the workspace (CONTRACT.md D3); usage names who and which agent spent it.

- `WorkspaceCredential`: the workspace's non-Anthropic keys and ChatGPT sign-in. The
  workspace's Anthropic key is a `Connection` with `project` NULL (`agentbuilder.0020`).
- `Workspace.agent_keys_enc` (keys an admin saved for agents only) is folded into those two
  and dropped: its Anthropic key becomes the workspace's Anthropic connection, the rest
  `WorkspaceCredential.provider_keys_enc`. Reversing rebuilds it from them. This WIDENS
  those keys on purpose (owner, 2026-10-18: existing data doesn't matter): every project of
  the workspace may now spend them, and units queued `no_credential` start on them. It never
  flips an unpinned project's vendor -- inference reads a project's own keys while it holds
  any (`harness.resolve._inferred_providers`).
- `ChatGptLogin` belongs to a workspace; `project` set makes it that project's override.
- `Workspace.harness`: the default a project without its own runs with.
- `AgentTurn.sent_by`, `LlmProxyUsage.user` / `.agent`: usage per person and per agent.

Every step reverses, so the desktop upgrade gate can roll back over a database holding a
project and come forward again.
"""

import json
import logging

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import OuterRef, Subquery

log = logging.getLogger(__name__)
ANTHROPIC = 'anthropic'


def _crypto():
    from devtools import crypto

    return crypto


def _owner_id(apps, workspace):
    if workspace.created_by_id:
        return workspace.created_by_id
    active = apps.get_model('devtools', 'WorkspaceMembership').objects.filter(
        workspace=workspace, status='active'
    )
    for members in (active.filter(role='owner'), active):
        if found := members.order_by('id').values_list('user_id', flat=True).first():
            return found
    return None


def fold_agent_keys(apps, schema_editor):
    crypto = _crypto()
    Workspace = apps.get_model('devtools', 'Workspace')
    WorkspaceCredential = apps.get_model('devtools', 'WorkspaceCredential')
    Connection = apps.get_model('agentbuilder', 'Connection')
    for ws in Workspace.objects.exclude(agent_keys_enc=None):
        try:
            keys = json.loads(crypto.decrypt(ws.agent_keys_enc))
        except Exception:
            log.warning('agent keys of workspace %s are unreadable; not carried over', ws.pk)
            continue
        anthropic = str(keys.pop(ANTHROPIC, '') or '').strip()
        rest = {k: str(v).strip() for k, v in keys.items() if str(v or '').strip()}
        if rest:
            WorkspaceCredential.objects.update_or_create(
                workspace=ws,
                defaults={'provider_keys_enc': crypto.encrypt(json.dumps(rest))},
            )
        owner_id = _owner_id(apps, ws)
        if anthropic and owner_id:
            Connection.objects.create(
                owner_id=owner_id,
                workspace=ws,
                project=None,
                integration=ANTHROPIC,
                name='Anthropic',
                public_config={},
                secret_config_enc=crypto.encrypt(json.dumps({'api_key': anthropic})),
            )


def unfold_agent_keys(apps, schema_editor):
    crypto = _crypto()
    Workspace = apps.get_model('devtools', 'Workspace')
    WorkspaceCredential = apps.get_model('devtools', 'WorkspaceCredential')
    Connection = apps.get_model('agentbuilder', 'Connection')
    for ws in Workspace.objects.all():
        keys = {}
        row = WorkspaceCredential.objects.filter(workspace=ws).first()
        if row is not None and row.provider_keys_enc:
            try:
                keys.update(json.loads(crypto.decrypt(row.provider_keys_enc)))
            except Exception:
                pass
        for conn in Connection.objects.filter(
            workspace=ws, project__isnull=True, integration=ANTHROPIC
        ).order_by('pk'):
            try:
                key = json.loads(crypto.decrypt(conn.secret_config_enc)).get('api_key')
            except Exception:
                key = None
            if key:
                keys[ANTHROPIC] = key
                break
        if keys:
            ws.agent_keys_enc = crypto.encrypt(json.dumps(keys))
            ws.save(update_fields=['agent_keys_enc'])


def fill_login_workspace(apps, schema_editor):
    ChatGptLogin = apps.get_model('devtools', 'ChatGptLogin')
    Project = apps.get_model('devtools', 'Project')
    of_project = Project.objects.filter(pk=OuterRef('project_id')).values('workspace_id')[:1]
    ChatGptLogin.objects.update(workspace_id=Subquery(of_project))
    # A sign-in in progress lives fifteen minutes; one with nowhere to belong is dropped.
    ChatGptLogin.objects.filter(workspace__isnull=True).delete()


def drop_workspace_logins(apps, schema_editor):
    apps.get_model('devtools', 'ChatGptLogin').objects.filter(project__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0164_conversation_model_project_default'),
        ('agentbuilder', '0021_connection_workspace'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkspaceCredential',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('provider_keys_enc', models.BinaryField(blank=True, null=True)),
                ('chatgpt_auth_enc', models.BinaryField(blank=True, null=True)),
                (
                    'workspace',
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='credential',
                        to='devtools.workspace',
                    ),
                ),
            ],
            options={
                'abstract': False,
            },
        ),
        migrations.RunPython(fold_agent_keys, unfold_agent_keys),
        migrations.RemoveField(
            model_name='workspace',
            name='agent_keys_enc',
        ),
        migrations.AddField(
            model_name='workspace',
            name='harness',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to='devtools.devtoolsharness',
            ),
        ),
        migrations.AddField(
            model_name='agentturn',
            name='sent_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='llmproxyusage',
            name='agent',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to='devtools.agent',
            ),
        ),
        migrations.AddField(
            model_name='llmproxyusage',
            name='user',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='chatgptlogin',
            name='workspace',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='+',
                to='devtools.workspace',
            ),
        ),
        migrations.RunPython(fill_login_workspace, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='chatgptlogin',
            name='workspace',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='+',
                to='devtools.workspace',
            ),
        ),
        migrations.AlterField(
            model_name='chatgptlogin',
            name='project',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='+',
                to='devtools.project',
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, drop_workspace_logins),
    ]
