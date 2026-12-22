from django.db import migrations, models


#: Check stamps a pre-upgrade repository-based check wrote; dropped so the first read asks the
#: account again instead of a stale refusal blocking runs.
_CHECK_KEYS = ('validated_at', 'validation_error', 'grant_expired', 'repo')


def backfill(apps, schema_editor):
    Project = apps.get_model('devtools', 'Project')
    Connection = apps.get_model('agentbuilder', 'Connection')
    Project.objects.exclude(github_repo='').update(repo_host='github')
    github = Connection.objects.filter(integration='github')
    for row in github.filter(project__isnull=False).select_related('project').order_by('pk'):
        workspace_id = row.workspace_id or row.project.workspace_id
        held = github.filter(project__isnull=True, workspace_id=workspace_id).exists()
        if held or workspace_id is None:
            row.delete()
            continue
        row.project_id, row.workspace_id = None, workspace_id
        row.save(update_fields=['project', 'workspace'])
    for row in github.all():
        config = {k: v for k, v in (row.public_config or {}).items() if k not in _CHECK_KEYS}
        if config != (row.public_config or {}):
            row.public_config = config
            row.save(update_fields=['public_config'])


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0206_github_identity'),
        ('agentbuilder', '0021_connection_workspace'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='repo_host',
            field=models.CharField(blank=True, db_default='', default='', max_length=20),
        ),
        migrations.AddField(
            model_name='project',
            name='repo_checked_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='project',
            name='repo_check_error',
            field=models.CharField(blank=True, db_default='', default='', max_length=300),
        ),
        migrations.AddField(
            model_name='project',
            name='repo_reachable',
            field=models.BooleanField(db_default=True, default=True),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
