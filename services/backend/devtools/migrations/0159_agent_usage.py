import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0158_agent_memory_pending'),
    ]

    operations = [
        migrations.CreateModel(
            name='AgentUsage',
            fields=[
                (
                    'id',
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name='ID'
                    ),
                ),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('session', models.PositiveIntegerField()),
                ('source', models.CharField(max_length=20)),
                ('status', models.CharField(max_length=16)),
                ('model', models.CharField(blank=True, default='', max_length=200)),
                ('input_tokens', models.PositiveBigIntegerField(default=0)),
                ('cached_input_tokens', models.PositiveBigIntegerField(default=0)),
                ('output_tokens', models.PositiveBigIntegerField(default=0)),
                ('cost_usd', models.DecimalField(decimal_places=6, max_digits=12, null=True)),
                (
                    'priced_by',
                    models.CharField(
                        choices=[
                            ('harness', 'Harness'),
                            ('catalog', 'Catalog'),
                            ('none', 'Unpriced'),
                        ],
                        max_length=8,
                    ),
                ),
                ('started_at', models.DateTimeField(null=True)),
                ('ended_at', models.DateTimeField()),
                ('duration_ms', models.PositiveIntegerField(null=True)),
                (
                    'agent',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='usage_rows',
                        to='devtools.agent',
                    ),
                ),
                (
                    'turn',
                    models.OneToOneField(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='+',
                        to='devtools.agentturn',
                    ),
                ),
            ],
            options={
                'ordering': ['-ended_at'],
                'indexes': [
                    models.Index(fields=['agent', 'ended_at'], name='agentusage_agent_ended_idx')
                ],
            },
        ),
    ]
