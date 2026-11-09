# Remove the Fast / Balanced / Quality built-ins.
#
# They were a TIER vocabulary — our words, not the user's — and they left the
# VENDOR to be inferred from whichever credentials happened to be connected,
# which is how a project meant for Gemini ran on Claude. The vendor harnesses
# seeded in 0083 replace them.
#
# Any project still pointing at one is RE-POINTED to `claude` first. Nothing is
# believed to be live on these, but this does not depend on that being true: a
# wrong guess would strand a real project at claim time, and the check is one
# query.
#
# `quick_fix` deliberately stays — the comment-fix workflow stamps it per ticket
# and no human ever chooses it, so it is not part of the vocabulary being removed.
from django.db import migrations

DROPPED = ['fast', 'balanced', 'quality']
REPLACEMENT = 'claude'


def drop(apps, schema_editor):
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    Project = apps.get_model('devtools', 'Project')
    moved = Project.objects.filter(harness_id__in=DROPPED).update(harness_id=REPLACEMENT)
    if moved:
        print(f'  re-pointed {moved} project(s) from a tier harness to {REPLACEMENT}')
    DevToolsHarness.objects.filter(id__in=DROPPED, is_builtin=True).delete()


def restore(apps, schema_editor):
    # Re-seeds the rows so a rollback finds them, but does NOT move projects back:
    # which of the three a project had is unrecoverable once merged into `claude`,
    # and guessing is worse than leaving it on an explicit vendor harness.
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    for hid, name, worker, review, extra in [
        ('fast', 'Fast', 'claude-haiku-4-5-20251001', 'claude-sonnet-4-6', False),
        ('balanced', 'Balanced', 'claude-haiku-4-5-20251001', 'claude-sonnet-4-6', True),
        ('quality', 'Quality', 'claude-sonnet-4-6', 'claude-opus-4-8', True),
    ]:
        DevToolsHarness.objects.update_or_create(id=hid, defaults={
            'name': name, 'description': '', 'is_builtin': True,
            'worker_model': worker, 'review_model': review,
            'premap_enabled': extra, 'arch_review_enabled': extra,
        })


class Migration(migrations.Migration):
    dependencies = [('devtools', '0083_vendor_harnesses')]
    operations = [migrations.RunPython(drop, restore)]
