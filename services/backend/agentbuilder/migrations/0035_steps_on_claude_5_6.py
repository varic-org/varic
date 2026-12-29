"""Agent steps a person pinned to Opus 5.5 or Sonnet 5.5 move to 5.6.

KEEP IN STEP with devtools 0225 (a migration does not import app code). No reverse: the old
ids are no longer catalog rows.
"""

from django.db import migrations

SUCCESSOR = {
    'claude-opus-5-5': 'claude-opus-5-6',
    'claude-sonnet-5-5': 'claude-sonnet-5-6',
}


def forwards(apps, schema_editor):
    for d in apps.get_model('agentbuilder', 'WorkflowDefinition').objects.all():
        changed = False
        for node in d.nodes or []:
            cfg = (node.get('config') or {}).get('cfg') or {}
            if node.get('type') == 'agent' and cfg.get('model') in SUCCESSOR:
                cfg['model'] = SUCCESSOR[cfg['model']]
                changed = True
        if changed:
            d.save(update_fields=['nodes'])


class Migration(migrations.Migration):
    dependencies = [('agentbuilder', '0034_one_chat_per_workspace')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
