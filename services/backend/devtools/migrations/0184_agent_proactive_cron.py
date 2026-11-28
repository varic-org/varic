from django.db import migrations, models

HOURLY = {1: '0 * * * *', 4: '0 */4 * * *'}
DAILY_DEFAULT = '0 9 * * *'


def to_cron(hours, at):
    if hours == 24:
        return f'{at.minute} {at.hour} * * *' if at else DAILY_DEFAULT
    return HOURLY.get(hours, '')


def to_hours(cron):
    return 0 if not cron else {c: h for h, c in HOURLY.items()}.get(cron, 24)


def forward(apps, schema_editor):
    Agent = apps.get_model('devtools', 'Agent')
    for agent in Agent.objects.filter(proactive__gt=0).only('proactive', 'proactive_at'):
        Agent.objects.filter(pk=agent.pk).update(
            proactive_cron=to_cron(agent.proactive, agent.proactive_at)
        )


def backward(apps, schema_editor):
    Agent = apps.get_model('devtools', 'Agent')
    for agent in Agent.objects.exclude(proactive_cron='').only('proactive_cron'):
        Agent.objects.filter(pk=agent.pk).update(proactive=to_hours(agent.proactive_cron))


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0183_agent_workdir'),
    ]

    operations = [
        migrations.AddField(
            model_name='agent',
            name='proactive_cron',
            field=models.CharField(blank=True, default='', max_length=100),
        ),
        migrations.AddField(
            model_name='agent',
            name='proactive_tz',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.RunPython(forward, backward),
        migrations.RemoveField(model_name='agent', name='proactive'),
        migrations.RenameField(model_name='agent', old_name='proactive_cron', new_name='proactive'),
    ]
