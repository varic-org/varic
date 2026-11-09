# DevToolsHarness: user-configurable model bundles replacing the fixed
# intelligence_level tiers. Seeds the 3 built-ins (fast/balanced/quality — model ids
# match the runner's TIER_CONFIG) and maps every existing project low→fast,
# medium→balanced, high→quality. intelligence_level is kept as deprecated fallback.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def seed_builtins_and_map(apps, schema_editor):
    DevToolsHarness = apps.get_model('devtools', 'DevToolsHarness')
    Project = apps.get_model('devtools', 'Project')

    builtins = [
        ('fast', {
            'name': 'Fast',
            'description': 'Cheapest and quickest: a fast worker model, single review pass.',
            'is_builtin': True,
            'worker_model': 'claude-haiku-4-5-20251001',
            'review_model': 'claude-sonnet-4-6',
            'premap_enabled': False,
            'arch_review_enabled': False,
        }),
        ('balanced', {
            'name': 'Balanced',
            'description': 'Fast worker with pre-mapping and architecture review.',
            'is_builtin': True,
            'worker_model': 'claude-haiku-4-5-20251001',
            'review_model': 'claude-sonnet-4-6',
            'premap_enabled': True,
            'arch_review_enabled': True,
        }),
        ('quality', {
            'name': 'Quality',
            'description': 'Strongest models everywhere: best results, highest cost.',
            'is_builtin': True,
            'worker_model': 'claude-sonnet-4-6',
            'review_model': 'claude-opus-4-8',
            'premap_enabled': True,
            'arch_review_enabled': True,
        }),
    ]
    for harness_id, defaults in builtins:
        DevToolsHarness.objects.update_or_create(id=harness_id, defaults=defaults)

    for level, harness_id in (('low', 'fast'), ('medium', 'balanced'), ('high', 'quality')):
        Project.objects.filter(intelligence_level=level).update(harness_id=harness_id)


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('devtools', '0072_project_review_identity'),
    ]

    operations = [
        migrations.CreateModel(
            name='DevToolsHarness',
            fields=[
                ('id', models.CharField(max_length=64, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=100)),
                ('description', models.CharField(blank=True, max_length=500)),
                ('is_builtin', models.BooleanField(default=False)),
                ('worker_model', models.CharField(max_length=100)),
                ('review_model', models.CharField(max_length=100)),
                ('premap_enabled', models.BooleanField(default=False)),
                ('arch_review_enabled', models.BooleanField(default=False)),
                ('agent_models', models.JSONField(default=dict)),
                ('owner', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='owned_harnesses', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['created_at'],
                'verbose_name_plural': 'harnesses',
            },
        ),
        migrations.AddField(
            model_name='project',
            name='harness',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.RESTRICT, related_name='projects', to='devtools.devtoolsharness'),
        ),
        migrations.AddField(
            model_name='run',
            name='harness_config',
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.RunPython(seed_builtins_and_map, migrations.RunPython.noop),
    ]
