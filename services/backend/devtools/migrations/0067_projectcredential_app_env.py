# Generated for per-project app-env (encrypted user env vars).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0066_cage_source_provenance'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectcredential',
            name='app_env_enc',
            field=models.BinaryField(blank=True, null=True),
        ),
    ]
