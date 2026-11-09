"""The two-vendor crews review on the vendor their name promises.

`claude_codex` ("Claude writes, ChatGPT reviews.") and `claude_gemini` ("Claude writes,
Gemini reviews.") were seeded by 0086 with EVERY persona pinned to Claude, the bughunter
included. The runner runs the per-ticket review on the bughunter's pin and only falls back
to the harness's review model when there is none, so the review model of both rows reviewed
nothing: a "Claude + Gemini" ticket reached Done without one Gemini call (2026-10-07).

Dropping the bughunter pin is the whole fix: the review falls to the row's own review
model. sherlock, architect and auditor keep their Claude pins.

Frozen copy, like 0086: a data migration describes the day it ran and does not import the
live table (`harness/builtins.py`, which the same change brings into line).
"""

from django.db import migrations

CREWS = ('claude_codex', 'claude_gemini')
PINNED = 'claude-sonnet-4-6'


def unpin(apps, schema_editor):
    Harness = apps.get_model('devtools', 'DevToolsHarness')
    for row in Harness.objects.filter(pk__in=CREWS, is_builtin=True):
        pins = dict(row.agent_models or {})
        if pins.pop('bughunter', None) == PINNED:
            row.agent_models = pins
            row.save(update_fields=['agent_models'])


def repin(apps, schema_editor):
    Harness = apps.get_model('devtools', 'DevToolsHarness')
    for row in Harness.objects.filter(pk__in=CREWS, is_builtin=True):
        pins = dict(row.agent_models or {})
        if 'bughunter' not in pins:
            row.agent_models = {**pins, 'bughunter': PINNED}
            row.save(update_fields=['agent_models'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0142_runjob_stop')]

    operations = [migrations.RunPython(unpin, repin)]
