"""Tickets, runs, jobs and the runner token are dropped, with the columns only they read.

Before the tables go: the beat row that requeued expired runs, worker units of kind
`tickets`, the `tickets` entry in each worker's kinds, and run sessions no chat built
(a workstream always has its chat).

Forward-only: the dropped tables and columns cannot be rebuilt from what remains.
"""

from django.db import migrations, models

BEAT = 'devtools.tasks.reap_expired_runs'


def forwards(apps, schema_editor):
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    HostWork = apps.get_model('devtools', 'HostWork')
    RunSession = apps.get_model('devtools', 'RunSession')

    PeriodicTask.objects.filter(task=BEAT).delete()
    HostWork.objects.filter(kind='tickets').delete()
    for name in ('WorkerHost', 'WorkerHostProject'):
        for row in apps.get_model('devtools', name).objects.all():
            kinds = [k for k in row.work_kinds or [] if k != 'tickets']
            if kinds != list(row.work_kinds or []):
                row.work_kinds = kinds
                row.save(update_fields=['work_kinds'])
    RunSession.objects.filter(build_session__isnull=True).delete()
    # Postgres refuses to alter a table whose deferred checks are still queued.
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute('SET CONSTRAINTS ALL IMMEDIATE')


class Migration(migrations.Migration):

    dependencies = [
        ('agentbuilder', '0032_workflows_without_defaults'),
        ('devtools', '0216_drop_lessons'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.DeleteModel(name='RunJob'),
        migrations.DeleteModel(name='Run'),
        migrations.DeleteModel(name='DevToolsTicket'),
        migrations.DeleteModel(name='RunnerToken'),
        migrations.RemoveField(
            model_name='project',
            name='delivery_mode',
        ),
        migrations.RemoveField(
            model_name='project',
            name='general_ticket_seq',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='auto_close',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='delivery_base_branch',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='delivery_mode',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='harness',
        ),
        migrations.RemoveField(
            model_name='runsession',
            name='ticket_seq',
        ),
        migrations.RemoveField(
            model_name='workerhost',
            name='runner_version',
        ),
        migrations.AlterField(
            model_name='hostwork',
            name='kind',
            field=models.CharField(choices=[('setup', 'Work out how to run this project'), ('rulebook_scan', "Learn this repo's conventions"), ('clone', 'Copy the code onto a worker'), ('purge', 'Remove the code from a worker'), ('agents', 'Run an agent turn'), ('check', "Run a job's check script")], default='setup', max_length=20),
        ),
    ]
