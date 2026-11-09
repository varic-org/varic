# Seed the built-in "Quick Fix" harness (id `quick_fix`): Sonnet writes, Sonnet
# reviews, nothing else — no repo pre-mapping, no architecture review. The fix
# template/seed default points at this harness. Idempotent (update_or_create),
# same shape as the 0073 built-ins.

from django.db import migrations


def seed_quick_fix(apps, schema_editor):
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    DevToolsHarness.objects.update_or_create(id='quick_fix', defaults={
        'name': 'Quick Fix',
        'description': 'Sonnet writes, Sonnet reviews. No extra passes.',
        'is_builtin': True,
        'worker_model': 'claude-sonnet-4-6',
        'review_model': 'claude-sonnet-4-6',
        'premap_enabled': False,
        'arch_review_enabled': False,
    })


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0074_runsession_harness'),
    ]

    operations = [
        migrations.RunPython(seed_quick_fix, migrations.RunPython.noop),
    ]
