"""Each usage row names who started its run and through what. Existing rows with a turn are
filled in: the turn's sender as the member (name, email); `via` from the turn's first event
(else its source, trigger or origin); a Slack run's Slack user id as `invoker_ref` (no name or
email was kept). Rows whose turn is gone stay blank."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

BATCH = 500
#: `agent_usage_people.VIA`, copied: a migration never imports app code.
VIA = {
    'app': 'app', 'extension': 'extension', 'slack': 'slack', 'schedule': 'schedule',
    'proactive': 'schedule', 'check': 'schedule', 'webhook': 'webhook',
}  # fmt: skip
PERSON = ('invoked_by', 'invoker_name', 'invoker_email', 'invoker_ref', 'via')


def _via(turn, first) -> str:
    if first in VIA:
        return VIA[first]
    kind = turn.trigger.kind if turn.trigger_id else ''
    if turn.source == 'ui':
        return 'app'
    if kind == 'schedule' or turn.origin == 'proactive':
        return 'schedule'
    return 'webhook' if kind == 'webhook' else 'other'


def backfill(apps, schema_editor):
    AgentUsage = apps.get_model('devtools', 'AgentUsage')
    AgentEvent = apps.get_model('devtools', 'AgentEvent')
    rows = (
        AgentUsage.objects.filter(turn__isnull=False)
        .select_related('turn__sent_by', 'turn__trigger')
        .order_by('pk')
    )
    last = 0
    while batch := list(rows.filter(pk__gt=last)[:BATCH]):
        last = batch[-1].pk
        events = {}
        for turn_id, source, payload in (
            AgentEvent.objects.filter(turn_id__in=[u.turn_id for u in batch])
            .order_by('id')
            .values_list('turn_id', 'source', 'payload')
        ):
            events.setdefault(turn_id, []).append((source, payload or {}))
        for u in batch:
            turn, seen = u.turn, events.get(u.turn_id, [])
            u.via = _via(turn, seen[0][0] if seen else None)
            if who := turn.sent_by:
                u.invoked_by = who
                u.invoker_name = (f'{who.first_name} {who.last_name}'.strip() or who.username)[:200]
                u.invoker_email = who.email
            elif u.via == 'slack':
                said = [
                    p['user']
                    for s, p in seen
                    if s == 'slack' and p.get('user') and not p.get('app')
                ]
                u.invoker_ref = str(said[-1])[:64] if said else ''
        AgentUsage.objects.bulk_update(batch, PERSON)


class Migration(migrations.Migration):
    dependencies = [
        ('devtools', '0222_used_sources'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='agentusage',
            name='invoked_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='agentusage',
            name='invoker_email',
            field=models.CharField(blank=True, default='', max_length=254),
        ),
        migrations.AddField(
            model_name='agentusage',
            name='invoker_name',
            field=models.CharField(blank=True, default='', max_length=200),
        ),
        migrations.AddField(
            model_name='agentusage',
            name='invoker_ref',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='agentusage',
            name='via',
            field=models.CharField(blank=True, default='', max_length=20),
        ),
        migrations.AddIndex(
            model_name='agentusage',
            index=models.Index(
                fields=['invoked_by', 'ended_at'], name='agentusage_invoker_ended_idx'
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
