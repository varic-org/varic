"""A conversation that names no model follows the project default ('').

The old default was Claude Haiku, so every conversation nobody pointed at a model holds it and
would run on Claude in a project that chose another AI; the short aliases an older client
wrote are no model id and are refused. Both become '' (the project default). No users yet:
nothing is grandfathered. Reverse puts the old default back on the blank rows.
"""

from django.db import migrations, models

_OLD_DEFAULT = 'claude-haiku-4-5-20251001'
_RETIRED = (_OLD_DEFAULT, 'haiku', 'claude-haiku-4-5', 'sonnet', 'opus', 'fable')


def forwards(apps, schema_editor):
    apps.get_model('devtools', 'DevToolsConversation').objects.filter(model__in=_RETIRED).update(
        model=''
    )


def backwards(apps, schema_editor):
    apps.get_model('devtools', 'DevToolsConversation').objects.filter(model='').update(
        model=_OLD_DEFAULT
    )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0163_endpoint_checks_reap_beat'),
    ]

    operations = [
        migrations.AlterField(
            model_name='devtoolsconversation',
            name='model',
            field=models.CharField(blank=True, default='', max_length=100),
        ),
        migrations.RunPython(forwards, backwards),
    ]
