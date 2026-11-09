# Seed the three VENDOR built-ins (`claude` / `codex` / `gemini`) that replace
# Fast / Balanced / Quality in the picker.
#
# A harness is now named for WHO does the work, because "Balanced" is our
# vocabulary, not the user's — and because the vendor was previously inferred
# from whichever keys happened to be connected, which silently ran Gemini-
# intended projects on Claude.
#
# The model columns here are PLACEHOLDERS. Every read path resolves a builtin
# per vendor and per tier before it reaches a runner (harness.resolve_*), so a
# better Gemini model reaches every Gemini project without editing this row.
# Writing real ids here is what would make it rot.
#
# The old tier rows are deliberately LEFT IN PLACE: every project created before
# today stores one of their ids, and deleting them would orphan those projects.
# They stop being offered, not being valid.
from django.db import migrations

VENDOR_HARNESSES = [
    ('claude', 'Claude'),
    ('codex', 'ChatGPT'),
    ('gemini', 'Gemini'),
]


def seed(apps, schema_editor):
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    for hid, name in VENDOR_HARNESSES:
        DevToolsHarness.objects.update_or_create(id=hid, defaults={
            'name': name,
            'description': '',
            'is_builtin': True,
            'worker_model': 'claude-haiku-4-5-20251001',
            'review_model': 'claude-sonnet-4-6',
            'premap_enabled': True,
            'arch_review_enabled': True,
        })


def unseed(apps, schema_editor):
    # Reversible, but only for the rows nothing points at yet — a project that
    # already chose one must not lose its harness on a rollback.
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    Project = apps.get_model('devtools', 'Project')
    for hid, _ in VENDOR_HARNESSES:
        if not Project.objects.filter(harness_id=hid).exists():
            DevToolsHarness.objects.filter(id=hid, is_builtin=True).delete()


class Migration(migrations.Migration):
    dependencies = [('devtools', '0082_project_provider_pin')]
    operations = [migrations.RunPython(seed, unseed)]
