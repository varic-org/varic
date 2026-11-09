import logging
from decimal import Decimal

from django.db import migrations

from llm_core.catalog.pricing import compute_cost_usd

log = logging.getLogger(__name__)
SETTLED = ('done', 'failed', 'cancelled')
MICRO = Decimal('0.000001')


def row_fields(turn) -> dict:
    """A frozen copy of the row computation as it was when this migration was written."""
    usage = turn.usage
    input_tokens, output_tokens = int(usage.get('input') or 0), int(usage.get('output') or 0)
    cached = int(usage.get('cached') or 0)
    model = usage.get('model') or turn.settings.get('model') or ''
    cost, priced_by = None, 'none'
    if usage.get('cost'):
        cost, priced_by = Decimal(str(usage['cost'])).quantize(MICRO), 'harness'
    elif model:
        priced = compute_cost_usd(model, input_tokens, output_tokens, cached_input_tokens=cached)
        if priced is not None:
            cost, priced_by = priced.quantize(MICRO), 'catalog'
    return {
        'agent_id': turn.agent_id, 'session': turn.session, 'source': turn.source,
        'status': turn.status, 'model': model, 'input_tokens': input_tokens,
        'cached_input_tokens': cached, 'output_tokens': output_tokens, 'cost_usd': cost,
        'priced_by': priced_by, 'started_at': turn.started_at, 'ended_at': turn.ended_at,
        'duration_ms': max(0, int((turn.ended_at - turn.started_at).total_seconds() * 1000)),
    }  # fmt: skip


def backfill(apps, schema_editor):
    AgentTurn, AgentUsage = (
        apps.get_model('devtools', 'AgentTurn'),
        apps.get_model('devtools', 'AgentUsage'),
    )
    turns = AgentTurn.objects.filter(status__in=SETTLED, ended_at__isnull=False).only(
        'agent_id', 'session', 'source', 'status', 'usage', 'settings', 'started_at', 'ended_at'
    )
    turns = turns.exclude(pk__in=AgentUsage.objects.filter(turn__isnull=False).values('turn_id'))
    batch = []
    for turn in turns.iterator(chunk_size=500):
        if not turn.usage:
            continue
        try:
            batch.append(AgentUsage(turn_id=turn.pk, **row_fields(turn)))
        except (ArithmeticError, TypeError, ValueError):
            log.warning('usage backfill skipped turn %s: unreadable usage', turn.pk, exc_info=True)
        if len(batch) == 500:
            AgentUsage.objects.bulk_create(batch)
            batch = []
    AgentUsage.objects.bulk_create(batch)


class Migration(migrations.Migration):
    dependencies = [('devtools', '0159_agent_usage')]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
