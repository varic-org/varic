"""Job LLM tokens and the proxy's usage rows (R435): a box job holds a token, never a model key.

Additive: two new tables, nothing existing changes.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('devtools', '0129_box_execution'),
    ]

    operations = [
        migrations.CreateModel(
            name='JobLlmToken',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('token_hash', models.CharField(max_length=64, unique=True)),
                ('prefix', models.CharField(max_length=12)),
                ('vendors', models.JSONField(default=list)),
                ('expires_at', models.DateTimeField()),
                ('revoked_at', models.DateTimeField(blank=True, null=True)),
                ('spend_cap_usd', models.DecimalField(decimal_places=6, max_digits=12)),
                ('host_work', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='llm_tokens', to='devtools.hostwork')),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='devtools.project')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='LlmProxyUsage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('vendor', models.CharField(max_length=16)),
                ('path', models.CharField(max_length=64)),
                ('model', models.CharField(blank=True, default='', max_length=100)),
                ('status', models.PositiveSmallIntegerField()),
                ('input_tokens', models.PositiveIntegerField(default=0)),
                ('output_tokens', models.PositiveIntegerField(default=0)),
                ('cache_read_tokens', models.PositiveIntegerField(default=0)),
                ('cache_write_tokens', models.PositiveIntegerField(default=0)),
                ('cost_usd', models.DecimalField(blank=True, decimal_places=6, max_digits=12, null=True)),
                ('ms', models.PositiveIntegerField(default=0)),
                ('host_work', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='llm_usage', to='devtools.hostwork')),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='devtools.project')),
                ('token', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='usage', to='devtools.jobllmtoken')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
    ]
