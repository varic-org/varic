"""Each project and workspace stores one model; it is filled from the harness each ran on."""

from django.db import migrations, models

#: The built-ins that are one vendor's: each runs that vendor's middle tier.
_VENDOR_BUILTINS = {'claude': 'anthropic', 'codex': 'openai', 'gemini': 'google'}


def _model_of(harness, pin=''):
    """The model a harness wrote with: a vendor built-in's middle tier on that vendor (a pinned
    project with no harness ran its pin's built-in), else its stored writer."""
    from llm_core.catalog import model_catalog_gen as catalog

    hid = getattr(harness, 'id', None) or {v: k for k, v in _VENDOR_BUILTINS.items()}.get(pin)
    vendor = _VENDOR_BUILTINS.get(hid or '')
    picked = catalog.model_for_tier('mid', vendor) if vendor else None
    return picked or (harness.worker_model if harness is not None else '') or ''


def backfill(apps, schema_editor):
    Project = apps.get_model('devtools', 'Project')
    Workspace = apps.get_model('devtools', 'Workspace')
    for ws in Workspace.objects.select_related('harness').exclude(harness=None):
        ws.model = _model_of(ws.harness)
        ws.save(update_fields=['model'])
    for p in Project.objects.select_related('harness', 'workspace__harness'):
        harness = p.harness or (p.workspace.harness if p.workspace_id else None)
        model = _model_of(harness, (p.provider_pin or '').strip()) if harness or p.provider_pin else ''
        if model:
            p.model = model
            p.save(update_fields=['model'])


class Migration(migrations.Migration):
    dependencies = [('devtools', '0219_drop_project_knowledge')]

    operations = [
        migrations.AddField(
            model_name='project',
            name='model',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AddField(
            model_name='workspace',
            name='model',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
