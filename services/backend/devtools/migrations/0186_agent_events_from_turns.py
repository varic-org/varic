"""Turns in flight get their events. A turn that waited behind its chat's run (no box work) or was
carried by another run (`answered_in`) becomes an event and leaves the chat: only the inbox makes
turns now, and a chat holds one active run (0187). Finished turns need none: the chat shows their
`prompt`. Event ids follow turn ids, so each chat keeps its order."""

from django.db import migrations

TURN_SETTINGS = ('model', 'effort', 'tools', 'worktree')
FACTS = {'slack_ts': 'ts', 'tagged': 'tagged', 'not_yours': 'not_yours', 'files': 'files'}


def source_of(t, settings):
    if t.source == 'review':
        return 'review'
    if t.origin == 'proactive':
        return 'proactive'
    if 'slack_event' in settings:
        return 'slack'
    return 'app' if t.source == 'ui' else 'schedule'


def forward(apps, schema_editor):
    Turn = apps.get_model('devtools', 'AgentTurn')
    Event = apps.get_model('devtools', 'AgentEvent')
    for t in Turn.objects.filter(status__in=['queued', 'running']).order_by('id'):
        settings = dict(t.settings or {})
        source = source_of(t, settings)
        facts = {new: settings.pop(old) for old, new in FACTS.items() if old in settings}
        carrier = settings.pop('answered_in', None)
        settings.pop('slack_event', None)
        run = {
            'settings': {k: settings[k] for k in TURN_SETTINGS if k in settings},
            'origin': t.origin,
            'reply_to': t.reply_to,
            **{k: settings[k] for k in ('approvals', 'job', 'review') if k in settings},
        }
        event = dict(source=source, agent_id=t.agent_id, session=t.session, text=t.prompt,
                     run=run, payload=facts, trigger_id=t.trigger_id, sent_by_id=t.sent_by_id)  # fmt: skip
        if carrier and Turn.objects.filter(pk=carrier, status__in=['queued', 'running']).exists():
            Event.objects.create(**event, status='running', turn_id=carrier)
            t.delete()
        elif t.work_id is None:
            Event.objects.create(**event, status='pending')
            t.delete()
        else:
            Event.objects.create(**event, status='running', turn_id=t.pk)
            Turn.objects.filter(pk=t.pk).update(settings=settings)


class Migration(migrations.Migration):
    dependencies = [('devtools', '0185_agent_event')]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
