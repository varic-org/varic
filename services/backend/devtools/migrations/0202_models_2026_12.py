"""Saved model choices move to the 2026-12 catalog.

The catalog (services/model_catalog.json) replaced every Anthropic, OpenAI and Gemini row
except Gemini 3.5 Flash Lite. A choice someone saved — a harness's models and crew pins, a
chat's model, an agent's model, a project's decision and setup model — would otherwise name
a model the picker no longer offers. Each old id moves to its same-tier successor.

What a run already USED (usage rows, message.model_used, token logs) is history and stays.

Frozen copy, like 0086/0143: a data migration describes the day it ran and does not import
the live table (`harness/builtins.py`, which the same change brings into line). No reverse:
the old ids are no longer catalog rows, so moving back would re-break the same choices.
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

#: (model, the plain-id fields on it that hold a CHOICE, not a record of a run).
FIELDS = (
    ('DevToolsHarness', ('worker_model', 'review_model')),
    ('DevToolsConversation', ('model',)),
    ('Agent', ('model',)),
    ('Project', ('decision_model',)),
    ('ProjectSetupRecipe', ('setup_model',)),
)


def forward(apps, schema_editor):
    for name, fields in FIELDS:
        Model = apps.get_model('devtools', name)
        for field in fields:
            for old, new in SUCCESSOR.items():
                Model.objects.filter(**{field: old}).update(**{field: new})
    Harness = apps.get_model('devtools', 'DevToolsHarness')
    for row in Harness.objects.exclude(agent_models={}):
        pins = dict(row.agent_models or {})
        moved = {k: SUCCESSOR.get(v, v) for k, v in pins.items()}
        if moved != pins:
            row.agent_models = moved
            row.save(update_fields=['agent_models'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0201_workspace_issue_tracker_detected')]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
