"""A box's token is stored as sha256; a workspace gets a default box; install tokens exist.

ONE-WAY. The data step hashes every existing plaintext token and blanks it, so reversing this
migration leaves boxes whose token nothing can check -- they re-enroll. uat had no enrolled
box when this shipped. The hash step runs LAST, after every ALTER (0127's reason: Postgres
refuses an ALTER TABLE with pending trigger events from earlier row updates).
"""

import hashlib

import devtools.models.runs.box_install_token
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def hash_existing_tokens(apps, schema_editor):
    WorkerHost = apps.get_model('devtools', 'WorkerHost')
    for host in WorkerHost.objects.exclude(token=''):
        WorkerHost.objects.filter(pk=host.pk).update(
            token_hash=hashlib.sha256(host.token.encode()).hexdigest(),
            token_prefix=host.token[:12],
            token='',
        )


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0127_box_workspace_scope'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='workerhost',
            name='os',
            field=models.CharField(blank=True, default='', max_length=60),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='previous_token_hash',
            field=models.CharField(blank=True, db_index=True, max_length=64, null=True),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='rotated_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='token_hash',
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
        migrations.AddField(
            model_name='workerhost',
            name='token_prefix',
            field=models.CharField(blank=True, default='', max_length=12),
        ),
        migrations.AddField(
            model_name='workspace',
            name='default_box',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='devtools.workerhost'),
        ),
        migrations.AlterField(
            model_name='workerhost',
            name='token',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.CreateModel(
            name='BoxInstallToken',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('token_hash', models.CharField(max_length=64, unique=True)),
                ('prefix', models.CharField(max_length=12)),
                ('expires_at', models.DateTimeField(default=devtools.models.runs.box_install_token._default_expiry)),
                ('used_at', models.DateTimeField(blank=True, null=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('host', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='install_tokens', to='devtools.workerhost')),
                ('workspace', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='box_install_tokens', to='devtools.workspace')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
        migrations.RunPython(hash_existing_tokens, reverse_code=migrations.RunPython.noop),
    ]
