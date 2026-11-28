import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

SOURCES = [
    ('app', 'A person in the app'),
    ('slack', 'Slack'),
    ('webhook', 'Webhook'),
    ('schedule', 'A schedule or job came due'),
    ('check', "A job's check script ran"),
    ('command', 'A background command ended'),
    ('proactive', 'Proactive check'),
    ('review', 'Memory review'),
    ('approval', 'An answer to a paused tool call'),
]
STATUSES = [
    ('received', 'Received'),
    ('pending', 'Pending'),
    ('running', 'Running'),
    ('done', 'Done'),
    ('failed', 'Failed'),
    ('cancelled', 'Cancelled'),
    ('dropped', 'Dropped'),
]


def fk(to, on_delete, related_name):
    return models.ForeignKey(
        blank=True, null=True, on_delete=on_delete, related_name=related_name, to=to
    )


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0184_agent_proactive_cron'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AgentEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('source', models.CharField(choices=SOURCES, max_length=12)),
                ('key', models.CharField(blank=True, default='', max_length=200)),
                ('status', models.CharField(choices=STATUSES, default='pending', max_length=12)),
                ('session', models.PositiveIntegerField(blank=True, null=True)),
                ('text', models.TextField(blank=True, default='')),
                ('run', models.JSONField(blank=True, default=dict)),
                ('payload', models.JSONField(blank=True, default=dict)),
                ('error', models.TextField(blank=True, default='')),
                ('claimed_at', models.DateTimeField(blank=True, null=True)),
                ('attempts', models.PositiveSmallIntegerField(default=0)),
                ('agent', fk('devtools.agent', django.db.models.deletion.CASCADE, 'events')),
                ('sent_by', fk(settings.AUTH_USER_MODEL, django.db.models.deletion.SET_NULL, '+')),
                ('trigger', fk('devtools.agenttrigger', django.db.models.deletion.SET_NULL, 'events')),
                ('turn', fk('devtools.agentturn', django.db.models.deletion.CASCADE, 'events')),
            ],
            options={
                'ordering': ['id'],
                'indexes': [
                    models.Index(fields=['status', 'agent', 'session', 'id'], name='agentevent_inbox_idx')
                ],
                'constraints': [
                    models.UniqueConstraint(condition=~models.Q(key=''), fields=('source', 'key'), name='agentevent_once'),
                    models.CheckConstraint(
                        condition=models.Q(status__in=['received', 'dropped', 'failed'])
                        | models.Q(agent__isnull=False, session__isnull=False),
                        name='agentevent_addressed',
                    ),
                    models.CheckConstraint(
                        condition=~models.Q(status__in=['running', 'done']) | models.Q(turn__isnull=False),
                        name='agentevent_ran_in_a_turn',
                    ),
                ],
            },
        ),
    ]
