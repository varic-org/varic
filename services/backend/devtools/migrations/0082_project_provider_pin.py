"""Project.provider_pin — the explicit model-provider choice ('' = infer).

Additive only. The desktop orchestrator already stores this per project and its
web API forwards it for cloud projects; without a backend column the field was
accepted by the proxy and silently dropped by ninja's extra='ignore' — the exact
accept-then-discard pattern web_schemas.py forbids for workspace_id. Non-secret;
validated against the model catalog's provider set at the API layer.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0081_provider_keys'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='provider_pin',
            field=models.CharField(blank=True, default='', max_length=40),
        ),
    ]
