"""AI providers → Check now: each API key's last vendor check, kept on the project's credential."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0126_host_work'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectcredential',
            name='provider_checks',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
