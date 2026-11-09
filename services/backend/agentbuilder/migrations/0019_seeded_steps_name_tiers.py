"""Seeded workflow steps name a TIER of the project default, not a Claude model.

The shipped defaults wrote 'sonnet' (the Slack lanes) and the materialized PR-review default
'claude-opus-4-8' / 'opus' into their agent steps, so a GPT-only project or one on its own
server ran its seeded workflows on Claude or not at all. A seeded row now says `tier:mid` /
`tier:best`, resolved per run against whatever AI the project selected.

Only a DEFAULT row nobody edited (`customized=False`) is renamed to a tier: a workflow a
person built, or a default they changed, keeps the model they chose, spelled as the catalog
spells it (`haiku` / `claude-haiku-4-5` -> `claude-haiku-4-5-20251001`, a retired
`claude-opus-4-6` -> `claude-opus-4-8`): a short alias or retired id is no model id, and an
unknown id is refused. The in-place upgrade on read judges a customized
row's unedited steps one by one (`seed_legacy.RETIRED_SEED_MODELS`), and it also catches a
step an older app wrote after this ran. No users yet: nothing is grandfathered.
"""

from django.db import migrations

#: Every Claude id a seed ever wrote (KEEP IN STEP with `seed_legacy.RETIRED_SEED_MODELS`;
#: a migration does not import app code).
_TIERS = {
    **dict.fromkeys(('haiku', 'claude-haiku-4-5', 'claude-haiku-4-5-20251001'), 'tier:cheap'),
    **dict.fromkeys(('sonnet', 'claude-sonnet-4-5', 'claude-sonnet-4-6'), 'tier:mid'),
    **dict.fromkeys(
        (
            'opus',
            'claude-opus-4-5',
            'claude-opus-4-6',
            'claude-opus-4-7',
            'claude-opus-4-8',
            'fable',
        ),
        'tier:best',
    ),
}
#: Each tier's catalog id when this ran (frozen here).
_CURRENT = {
    'tier:cheap': 'claude-haiku-4-5-20251001',
    'tier:mid': 'claude-sonnet-4-6',
    'tier:best': 'claude-opus-4-8',
}
#: Any id a seed wrote that the catalog no longer knows (a short alias or a retired full id)
#: -> the current catalog id at its tier. `fable` is its own model, not the best tier's.
_FULL = {
    **{m: _CURRENT[t] for m, t in _TIERS.items() if m != _CURRENT[t]},
    'fable': 'claude-fable-5',
}
#: What the last seed before tiers wrote for each.
_BACK = {
    'tier:cheap': 'claude-haiku-4-5-20251001',
    'tier:mid': 'sonnet',
    'tier:best': 'claude-opus-4-8',
}


def _rewrite(rows, mapping):
    for d in rows:
        changed = False
        for node in d.nodes or []:
            cfg = (node.get('config') or {}).get('cfg') or {}
            if node.get('type') == 'agent' and cfg.get('model') in mapping:
                cfg['model'] = mapping[cfg['model']]
                changed = True
        if changed:
            d.save(update_fields=['nodes'])


def _workflows(apps):
    WorkflowDefinition = apps.get_model('agentbuilder', 'WorkflowDefinition')
    seeded = WorkflowDefinition.objects.filter(kind='default', customized=False)
    return seeded, WorkflowDefinition.objects.exclude(pk__in=seeded)


def forwards(apps, schema_editor):
    seeded, others = _workflows(apps)
    _rewrite(seeded, _TIERS)
    _rewrite(others, _FULL)


def backwards(apps, schema_editor):
    _rewrite(_workflows(apps)[0], _BACK)


class Migration(migrations.Migration):
    dependencies = [('agentbuilder', '0018_proposal_executing')]

    operations = [migrations.RunPython(forwards, backwards)]
