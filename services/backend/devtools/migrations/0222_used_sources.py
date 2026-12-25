"""Which connections an agent turn dialled and an AI Chat answer read: who may see the result."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0221_drop_harnesses'),
    ]

    operations = [
        migrations.AddField(
            model_name='agentturn',
            name='used_sources',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='devtoolsmessage',
            name='used_sources',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
