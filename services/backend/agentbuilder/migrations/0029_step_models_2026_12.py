"""Agent steps a person pinned to a model move to the 2026-12 catalog.

The catalog (services/model_catalog.json) replaced every Anthropic, OpenAI and Gemini row
except Gemini 3.5 Flash Lite. A seeded step names a tier and needs nothing; a step a person
pinned (or one 0019 spelled in full) names a model id the picker no longer offers. Each old
id moves to its same-tier successor. KEEP IN STEP with devtools 0202 (a migration does not
import app code).

No reverse: the old ids are no longer catalog rows, so moving back would re-break the steps.
"""

from django.db import migrations

SUCCESSOR = {
    'claude-fable-5': 'claude-fable-5-2',
    'claude-opus-4-8': 'claude-opus-5-5',
    'claude-sonnet-4-6': 'claude-sonnet-5-5',
    'claude-haiku-4-5': 'claude-haiku-5-5',
    'claude-haiku-4-5-20251001': 'claude-haiku-5-5',
    'gpt-5.6-sol': 'gpt-6.2-sol',
    'gpt-5.6-terra': 'gpt-6.1-terra',
    'gpt-5.6-luna': 'gpt-6-luna',
    'gemini-3.1-pro-preview': 'gemini-4-neon',
    'gemini-3.6-flash': 'gemini-4-hydrogen',
}


def forwards(apps, schema_editor):
    WorkflowDefinition = apps.get_model('agentbuilder', 'WorkflowDefinition')
    for d in WorkflowDefinition.objects.all():
        changed = False
        for node in d.nodes or []:
            cfg = (node.get('config') or {}).get('cfg') or {}
            if node.get('type') == 'agent' and cfg.get('model') in SUCCESSOR:
                cfg['model'] = SUCCESSOR[cfg['model']]
                changed = True
        if changed:
            d.save(update_fields=['nodes'])


class Migration(migrations.Migration):
    dependencies = [('agentbuilder', '0028_cost_usd_eight_places')]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
