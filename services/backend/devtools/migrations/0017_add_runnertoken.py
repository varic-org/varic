import secrets
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import devtools.models


def _token():
    return secrets.token_hex(32)


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0016_add_runjob'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RunnerToken',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('token', models.CharField(default=_token, max_length=64, unique=True)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='runner_token', to=settings.AUTH_USER_MODEL)),
            ],
        ),
    ]
