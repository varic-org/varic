from django.db import migrations, models


# 4 → 3 intelligence tiers. Forward remap of stored values on BOTH Project and Run:
#   conservative -> low, medium -> low, intelligent -> medium, very_intelligent -> high
FORWARD = {
    'conservative': 'low',
    'medium': 'low',
    'intelligent': 'medium',
    'very_intelligent': 'high',
}
# Best-effort inverse. `low` collapsed two old tiers (conservative + medium) so its
# reverse is ambiguous — pick 'medium' (the prior default-ish behaviour).
REVERSE = {
    'low': 'medium',
    'medium': 'intelligent',
    'high': 'very_intelligent',
}


def _remap(apps, mapping):
    for model_name in ('Project', 'Run'):
        Model = apps.get_model('devtools', model_name)
        for old, new in mapping.items():
            Model.objects.filter(intelligence_level=old).update(intelligence_level=new)


def forwards(apps, schema_editor):
    _remap(apps, FORWARD)


def backwards(apps, schema_editor):
    _remap(apps, REVERSE)


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0052_reasoningbank_mode_gating'),
    ]

    operations = [
        # Remap stored values FIRST (while the old tier strings are still present),
        # then narrow the choices/defaults to the new 3-tier set.
        migrations.RunPython(forwards, backwards),
        migrations.AlterField(
            model_name='project',
            name='intelligence_level',
            field=models.CharField(
                choices=[('low', 'Low'), ('medium', 'Medium'), ('high', 'High')],
                default='low',
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name='run',
            name='intelligence_level',
            field=models.CharField(default='low', max_length=20),
        ),
    ]
