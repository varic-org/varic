"""A project chooses whose AI it spends (`Project.ai_source`), and a workspace connects a model
server of its own (`WorkspaceCredential.endpoint_enc`).

Both columns are new and empty: an existing project reads '' (never chosen), which resolves
exactly as before -- its own keys per provider, else its workspace's. Nothing is backfilled.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0168_agent_workspace_names'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='ai_source',
            field=models.CharField(
                blank=True,
                choices=[('workspace', 'Workspace AI'), ('own', "This project's own keys")],
                db_default='',
                default='',
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name='workspacecredential',
            name='endpoint_enc',
            field=models.BinaryField(blank=True, null=True),
        ),
    ]
