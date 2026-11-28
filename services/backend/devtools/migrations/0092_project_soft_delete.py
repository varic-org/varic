"""Soft delete for Project — the field that lets a teardown instruction outlive a delete.

Additive and nullable: every existing project has `deleted_at = NULL`, which `Project.access_q`
reads as "not deleted", so nothing changes for any live project.

WHY A SOFT DELETE AT ALL. `RunnerInstance.project` is `on_delete=CASCADE`. A hard delete
therefore removes the row that carries `desired=ABSENT` — the only instruction that tells the
box-side converger to disable the systemd unit — so the unit and its env file were orphaned and
restarted every 10s indefinitely (six such units were found on one of our boxes, one at 245,801
restarts). `delete_project` carried this as a KNOWN LIMITATION for months, with the intended fix
noted as "set desired=ABSENT, wait for the converger, then delete" — which cannot be done inside
an HTTP request. Marking the row instead makes the wait asynchronous, and
`devtools.tasks.purge_deleted_projects` finishes it.

Indexed because every access check now filters on it (`Project.access_q`, 63+ call sites).
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0091_user_owned_branch'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='deleted_at',
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]
