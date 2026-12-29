"""Saved choices of Opus 5.5 and Sonnet 5.5 move to 5.6, which took their catalog rows.

What a run already used (usage rows, message.model_used, token logs) is history and stays.
KEEP IN STEP with agentbuilder 0035. No reverse: the old ids are no longer catalog rows.
"""

from django.db import migrations

SUCCESSOR = {
    'claude-opus-5-5': 'claude-opus-5-6',
    'claude-sonnet-5-5': 'claude-sonnet-5-6',
}

#: (model, field) that hold a CHOICE, not a record of a run.
FIELDS = (
    ('Project', 'model'),
    ('Workspace', 'model'),
    ('DevToolsConversation', 'model'),
    ('Agent', 'model'),
    ('ProjectSetupRecipe', 'setup_model'),
)


def forward(apps, schema_editor):
    for old, new in SUCCESSOR.items():
        for name, field in FIELDS:
            rows = apps.get_model('devtools', name).objects.filter(**{field: old})
            rows.update(**{field: new})
        # A chat model picked as the decision model is stored with its provider.
        apps.get_model('devtools', 'Project').objects.filter(
            decision_model=f'llm:anthropic/{old}'
        ).update(decision_model=f'llm:anthropic/{new}')
        # The model an agent's channel router was given.
        for trigger in apps.get_model('devtools', 'AgentTrigger').objects.filter(config__model=old):
            trigger.config = {**trigger.config, 'model': new}
            trigger.save(update_fields=['config'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0224_agentevent_teams')]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
