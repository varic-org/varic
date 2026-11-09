# Retier the three vendor built-ins and seed the three CROSS-VENDOR built-ins.
#
# Retier (2026-08-10): worker cheap->mid, review mid->best, with persona pins
# (sherlock=worker tier, architect=review tier, bughunter/auditor=mid — scan-
# shaped work must not ride the review slot now that review means best).
#
# The vendor rows now carry their OWN vendor's EXPLICIT ids. 0083 seeded
# placeholder claude ids on the theory that "every read path resolves per
# vendor" — true on desktop only. Cloud `_harness_config` returns these columns
# RAW (no cloud-side re-resolution exists), so the placeholders WERE cloud
# behavior: codex/gemini projects were handed Claude ids at claim. Seeding real
# ids fixes that live bug. The known cost is the rot 0083 warned about — a
# catalog move now needs a data migration; this migration is itself the proof.
#
# The cross rows keep explicit ids for the same reason, plus one more: they are
# deliberately NOT in the orchestrator's BUILTIN_TIERS / HARNESS_PROVIDER, so
# the single-provider re-pointing machinery passes them through untouched and
# the foreign review slot survives on desktop too.
#
# Efforts follow the FB-19 rule: a value only where the slot model's catalog
# reasoning_levels actually lists it (gemini rows have no ladder -> NULL).
from django.db import migrations

VENDOR_RETIER = {
    'claude': {'worker_model': 'claude-sonnet-4-6', 'review_model': 'claude-opus-4-8',
               'worker_effort': 'medium', 'review_effort': 'high',
               'agent_models': {'sherlock': 'claude-sonnet-4-6', 'bughunter': 'claude-sonnet-4-6',
                                'architect': 'claude-opus-4-8', 'auditor': 'claude-sonnet-4-6'}},
    'codex': {'worker_model': 'gpt-5.6-terra', 'review_model': 'gpt-5.6-sol',
              'worker_effort': 'medium', 'review_effort': 'high',
              'agent_models': {'sherlock': 'gpt-5.6-terra', 'bughunter': 'gpt-5.6-terra',
                               'architect': 'gpt-5.6-sol', 'auditor': 'gpt-5.6-terra'}},
    'gemini': {'worker_model': 'gemini-3.6-flash', 'review_model': 'gemini-3.1-pro-preview',
               'worker_effort': None, 'review_effort': None,
               'agent_models': {'sherlock': 'gemini-3.6-flash', 'bughunter': 'gemini-3.6-flash',
                                'architect': 'gemini-3.1-pro-preview', 'auditor': 'gemini-3.6-flash'}},
}

# What 0083 left in the columns (0085 added the efforts as NULL) — the rollback
# target for the vendor rows.
VENDOR_PREVIOUS = {'worker_model': 'claude-haiku-4-5-20251001', 'review_model': 'claude-sonnet-4-6',
                   'worker_effort': None, 'review_effort': None, 'agent_models': {}}

CROSS_HARNESSES = [
    ('claude_codex', 'Claude + ChatGPT', 'Claude writes, ChatGPT reviews.',
     {'worker_model': 'claude-sonnet-4-6', 'review_model': 'gpt-5.6-sol',
      'worker_effort': 'medium', 'review_effort': 'high',
      'agent_models': {'sherlock': 'claude-sonnet-4-6', 'bughunter': 'claude-sonnet-4-6',
                       'architect': 'claude-opus-4-8', 'auditor': 'claude-sonnet-4-6'}}),
    ('claude_gemini', 'Claude + Gemini', 'Claude writes, Gemini reviews.',
     {'worker_model': 'claude-sonnet-4-6', 'review_model': 'gemini-3.1-pro-preview',
      'worker_effort': 'medium', 'review_effort': None,
      'agent_models': {'sherlock': 'claude-sonnet-4-6', 'bughunter': 'claude-sonnet-4-6',
                       'architect': 'claude-opus-4-8', 'auditor': 'claude-sonnet-4-6'}}),
    ('claude_codex_gemini', 'Claude + ChatGPT + Gemini',
     'Claude writes, ChatGPT hunts bugs and reviews, Gemini maps, Claude arbitrates.',
     {'worker_model': 'claude-sonnet-4-6', 'review_model': 'gpt-5.6-sol',
      'worker_effort': 'medium', 'review_effort': 'high',
      'agent_models': {'sherlock': 'gemini-3.6-flash', 'bughunter': 'gpt-5.6-terra',
                       'architect': 'claude-opus-4-8', 'auditor': 'claude-sonnet-4-6'}}),
]


def apply(apps, schema_editor):
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    for hid, fields in VENDOR_RETIER.items():
        DevToolsHarness.objects.filter(id=hid, is_builtin=True).update(**fields)
    for hid, name, desc, fields in CROSS_HARNESSES:
        DevToolsHarness.objects.update_or_create(id=hid, defaults={
            'name': name, 'description': desc, 'is_builtin': True,
            'premap_enabled': True, 'arch_review_enabled': True, **fields})


def reverse(apps, schema_editor):
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    Project = apps.get_model('devtools', 'Project')
    for hid in VENDOR_RETIER:
        DevToolsHarness.objects.filter(id=hid, is_builtin=True).update(**VENDOR_PREVIOUS)
    # Guarded unseed (0083's pattern): a cross row a project already chose stays —
    # Project.harness is on_delete=RESTRICT, and losing the harness on rollback
    # would strand the project at claim time. KNOWN, ACCEPTED GAP: the guard
    # checks Project only. RunSession.harness is on_delete=SET_NULL, so a
    # workflow session pinned to a cross row (with no project on it) silently
    # loses its override on rollback and inherits the project default — a lane
    # falling back to a coarser harness on an explicit rollback is tolerable,
    # a rollback that cannot run is not.
    for hid, _, _, _ in CROSS_HARNESSES:
        if not Project.objects.filter(harness_id=hid).exists():
            DevToolsHarness.objects.filter(id=hid, is_builtin=True).delete()


class Migration(migrations.Migration):
    dependencies = [('devtools', '0085_harness_slot_effort')]
    operations = [migrations.RunPython(apply, reverse)]
