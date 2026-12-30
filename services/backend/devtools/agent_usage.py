from __future__ import annotations

import logging
import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Avg, Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import TruncDate

from llm_core.catalog.pricing import compute_cost_usd

from . import agent_usage_people as people
from . import chat_channels, hidden_words, outside_people
from .models import AgentTurn, AgentUsage, ExtensionBuild

log = logging.getLogger(__name__)
PricedBy = AgentUsage.PricedBy
MICRO = Decimal('0.000001')


def _price(
    model: str, usage: dict, input_tokens: int, output_tokens: int, cached: int, provider: str = ''
):
    # What a gateway billed (`agents_core.gateway_cost`): exact, a real 0 included.
    if usage.get('cost_source') == 'vendor' and usage.get('cost') is not None:
        return Decimal(str(usage['cost'])).quantize(MICRO), PricedBy.VENDOR
    # Pi and Claude report 0 when they know no price, so 0 falls through to the catalog.
    if usage.get('cost'):
        return Decimal(str(usage['cost'])).quantize(MICRO), PricedBy.HARNESS
    cost = (
        compute_cost_usd(
            model, input_tokens, output_tokens, cached_input_tokens=cached, provider=provider
        )
        if model
        else None
    )
    if cost is None:
        return None, PricedBy.NONE
    return cost.quantize(MICRO), PricedBy.CATALOG


def row_fields(turn: AgentTurn) -> dict:
    usage = turn.usage
    input_tokens, output_tokens = int(usage.get('input') or 0), int(usage.get('output') or 0)
    cached = int(usage.get('cached') or 0)
    model = usage.get('model') or turn.settings.get('model') or ''
    provider = turn.settings.get('provider') or turn.agent.provider
    cost, priced_by = _price(model, usage, input_tokens, output_tokens, cached, provider)
    ended = turn.ended_at
    return {
        'agent_id': turn.agent_id, 'session': turn.session, 'source': turn.source,
        'status': turn.status, 'model': model, 'input_tokens': input_tokens,
        'cached_input_tokens': cached, 'output_tokens': output_tokens, 'cost_usd': cost,
        'priced_by': priced_by, 'started_at': turn.started_at, 'ended_at': ended,
        'duration_ms': max(0, int((ended - turn.started_at).total_seconds() * 1000)),
        **people.fields(turn),
    }  # fmt: skip


def record(turn: AgentTurn, ran: bool) -> AgentUsage | None:
    """A run is a turn that reached the box: it was RUNNING when it settled, or it has usage."""
    if not (ran or turn.usage):
        return None
    try:
        with transaction.atomic():
            return AgentUsage.objects.get_or_create(turn=turn, defaults=row_fields(turn))[0]
    except Exception:
        log.exception('usage for turn %s not recorded', turn.pk)
        return None


def late(turn: AgentTurn, usage) -> None:
    zero = AgentUsage.objects.filter(turn=turn, input_tokens=0, output_tokens=0)
    if usage and not turn.usage and zero.exists():
        AgentTurn.objects.filter(pk=turn.pk).update(usage=usage)
        turn.usage = usage
        zero.update(**row_fields(turn))


RECENT = 25
OUTCOME = 200
#: A chat message's origin: '<Channel> #where · who' or '<Channel> DM · who'.
CHAT = r'^{}\s+(#[^·]+|DM)(?:\s*·\s*(.*))?$'
MARKS = str.maketrans('', '', '#*`>_')


def _line(text) -> str:
    return next((x.strip() for x in (text or '').translate(MARKS).splitlines() if x.strip()), '')


def outcome(turn: AgentTurn | None, status: str, hidden=False) -> str:
    """What a run came to, in one line: its answer's first line, or why it failed. `hidden`: it
    used a connection the reader may not use, so neither is said."""
    if status == AgentTurn.Status.CANCELLED:
        return 'Stopped'
    if turn is None:
        return 'Failed' if status == AgentTurn.Status.FAILED else ''
    if hidden:
        return 'Failed' if status == AgentTurn.Status.FAILED else hidden_words.OUTCOME
    if status == AgentTurn.Status.FAILED:
        why = _line(turn.error)
        return f'Failed: {why}'[:OUTCOME] if why else 'Failed'
    said = _line(turn.final_text)
    return (
        'No answer'
        if not said
        else 'Nothing to raise'
        if said.startswith('NOTHING')
        else said[:OUTCOME]
    )


def started_by(turn: AgentTurn | None, source: str, viewer_id: int | None, person: str = '') -> str:
    """Who or what started a run: You (or the person), CLI, a person in a chat channel, or its trigger; a
    person with what they started it from, when that was not the app."""
    origin = turn.origin if turn else ''
    if origin == 'proactive':
        return 'Scheduled check'
    if source == 'ui':
        who = turn and turn.sent_by
        return 'You' if who is None or who.pk == viewer_id else who.get_full_name() or who.username
    if source == 'cli':
        return 'CLI'
    for name in (c.name for c in chat_channels.registry().values()):
        if said := re.match(CHAT.format(re.escape(name)), origin):
            channel, who = said[1].strip(), (person or said[2] or '').strip()
            return f'{who} in {channel}' if who else f'{name} {channel}'
    if turn and turn.sent_by and not turn.trigger:  # a person started it outside the app
        who = turn.sent_by
        name = 'You' if who.pk == viewer_id else who.get_full_name() or who.username
        return f'{name} · {origin}' if origin else name
    kind = turn.trigger.kind if turn and turn.trigger else ''
    if kind == 'schedule':
        return f'Schedule · {origin}' if origin else 'Schedule'
    if kind == 'webhook' or origin == 'webhook':
        said = '' if origin in ('', 'webhook') else origin
        return ' · '.join(filter(None, (person, said))) or 'Webhook'
    if person:
        return f'{person} in {origin}' if origin else person
    return origin or ('A trigger' if source == 'trigger' else source)


def _f(value) -> float:
    return float(value or 0)


def failed_builds(turn_ids=None):
    """Chrome extension builds that failed: a run that ended without one is not a success.
    With turn ids, {turn id: why}; without, the subquery a usage row tests itself against."""
    rows = ExtensionBuild.objects.filter(status=ExtensionBuild.Status.FAILED)
    if turn_ids is None:
        return rows.filter(agent_turn=OuterRef('turn_id'))
    return dict(rows.filter(agent_turn__in=turn_ids).values_list('agent_turn', 'failure_reason'))


def build_outcome(why: str) -> str:
    return f'Build failed: {why}'[:OUTCOME]


def with_builds(turns: list[dict]) -> list[dict]:
    """Turns as the app reads them (`agents.turn_out`), each failed build's run saying so."""
    why = failed_builds([t['id'] for t in turns])
    for t in turns:
        if t['id'] in why:
            t['build_failed'] = build_outcome(why[t['id']])
    return turns


def window(days: int, tz: ZoneInfo) -> tuple:
    """(first day, its midnight in `tz`) of the last `days` days, today included."""
    first = datetime.now(tz).date() - timedelta(days=days - 1)
    return first, datetime.combine(first, time.min, tzinfo=tz)


def report(agent, days: int, tz: ZoneInfo, viewer=None) -> dict:
    """What its runs cost and came to, as `viewer` may read it."""
    from .agents_seen import hidden
    from .connection_scope import through

    viewer_id = getattr(viewer, 'pk', None)
    first, since = window(days, tz)
    rows = AgentUsage.objects.filter(agent=agent, ended_at__gte=since).annotate(
        build_failed=Exists(failed_builds())
    )
    failed = Count('id', filter=Q(status=AgentTurn.Status.FAILED) | Q(build_failed=True))
    spend = {'cost': Sum('cost_usd'), 'tokens': Sum(F('input_tokens') + F('output_tokens'))}
    t = rows.aggregate(
        runs=Count('id'), failed=failed, cost=Sum('cost_usd'), priced=Count('cost_usd'),
        unpriced=Count('id', filter=Q(cost_usd__isnull=True) & (Q(input_tokens__gt=0) | Q(output_tokens__gt=0))),
        input=Sum('input_tokens'), cached=Sum('cached_input_tokens'), output=Sum('output_tokens'),
        duration=Avg('duration_ms'),
    )  # fmt: skip
    runs, priced = t['runs'], t['priced']
    tokens = (t['input'] or 0) + (t['output'] or 0)
    by_day = {
        d['day']: d
        for d in rows.annotate(day=TruncDate('ended_at', tzinfo=tz))
        .values('day')
        .annotate(runs=Count('id'), failed=failed, **spend)
    }

    def group(key):
        found = rows.values(key).annotate(runs=Count('id'), priced=Count('cost_usd'), **spend)
        out = [{key: g[key], 'runs': g['runs'], 'cost_usd': _f(g['cost']) if g['priced'] else None,
                'tokens': g['tokens'] or 0} for g in found]  # fmt: skip
        return sorted(out, key=lambda g: -(g['cost_usd'] or 0))

    recent = list(
        rows.select_related('turn__trigger', 'turn__sent_by', 'person__user').order_by('-ended_at')[
            :RECENT
        ]
    )
    why = failed_builds([u.turn_id for u in recent if u.turn_id])
    closed = hidden(through(agent, viewer), [u.turn for u in recent]) if viewer else {}
    return {
        'days': days, 'tz': str(tz),
        'totals': {'runs': runs, 'failed': t['failed'], 'cost_usd': _f(t['cost']),
                   'unpriced_runs': t['unpriced'], 'input_tokens': t['input'] or 0,
                   'cached_input_tokens': t['cached'] or 0, 'output_tokens': t['output'] or 0},
        'per_run': {'cost_usd': _f(t['cost']) / priced if priced else None,
                    'tokens': tokens / runs if runs else None,
                    'duration_ms': t['duration']},
        'daily': [
            {'date': (d := first + timedelta(days=i)).isoformat(),
             'runs': (r := by_day.get(d, {})).get('runs', 0), 'failed': r.get('failed', 0),
             'cost_usd': _f(r.get('cost')), 'tokens': r.get('tokens') or 0}
            for i in range(days)
        ],
        'by_model': group('model'),
        'by_source': group('source'),
        'by_person': people.by_person(rows, viewer_id),
        'recent': [
            {'turn_id': u.turn_id, 'session': u.session, 'source': u.source,
             'status': AgentTurn.Status.FAILED if u.turn_id in why else u.status,
             'model': u.model, 'input_tokens': u.input_tokens, 'cached_input_tokens': u.cached_input_tokens,
             'output_tokens': u.output_tokens,
             'cost_usd': None if u.cost_usd is None else float(u.cost_usd),
             'priced_by': u.priced_by, 'duration_ms': u.duration_ms, 'ended_at': u.ended_at,
             'chat_exists': u.turn_id is not None,
             'outcome': outcome(u.turn, u.status, True) if u.turn_id in closed
             else build_outcome(why[u.turn_id]) if u.turn_id in why
             else outcome(u.turn, u.status),
             'started_by': started_by(u.turn, u.source, viewer_id, outside_people.label(u.person))}
            for u in recent
        ],
    }  # fmt: skip
