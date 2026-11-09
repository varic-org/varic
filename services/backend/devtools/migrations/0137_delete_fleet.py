"""The shared fleet is gone: drop `RunnerInstance` and its beat schedules.

IRREVERSIBLE FOR DATA. Reversing recreates an EMPTY table; the rows only come back from the
backup taken before this ran.
"""

from django.db import migrations

FLEET_TASKS = [
    'devtools.tasks.reconcile_runner_failures',
    'devtools.tasks.evaluate_runner_capacity',
    'devtools.tasks.reap_idle_runners',
    'devtools.tasks.teardown_runner',
]


def drop_schedules(apps, schema_editor):
    apps.get_model('django_celery_beat', 'PeriodicTask').objects.filter(
        task__in=FLEET_TASKS
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0136_setup_conversation_inbox'),
        ('django_celery_beat', '0018_improve_crontab_helptext'),
    ]

    operations = [
        migrations.RunPython(drop_schedules, migrations.RunPython.noop),
        migrations.DeleteModel(name='RunnerInstance'),
    ]
