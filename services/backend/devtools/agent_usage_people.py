"""Who started each run, and usage per person: the app's member, the extension's builder, or the
person who asked through a channel (`outside_people`), counted under the member they are linked to."""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Sum

from . import outside_people
from .models import AgentEvent, AgentUsage, OutsidePerson

Source, Via = AgentEvent.Source, AgentUsage.Via
NOBODY, UNKNOWN = 'Not started by a person', 'Unknown (before tracking)'
VIA = {
    Source.APP: Via.APP, Source.EXTENSION: Via.EXTENSION, Source.SLACK: Via.SLACK,
    Source.SCHEDULE: Via.SCHEDULE, Source.PROACTIVE: Via.SCHEDULE, Source.CHECK: Via.SCHEDULE,
    Source.WEBHOOK: Via.WEBHOOK, Source.TEAMS: Via.TEAMS,
}  # fmt: skip
PERSON = (
    'invoked_by',
    'person',
    'person__user',
    'person__name',
    'person__email',
    'person__ref',
    'person__via',
    'person__vouched',
)


def _via(turn, first) -> str:
    if first in VIA:
        return VIA[first]
    kind = turn.trigger.kind if turn.trigger_id else ''
    if turn.source == 'ui':
        return Via.APP
    if kind == 'schedule' or turn.origin == 'proactive':
        return Via.SCHEDULE
    return Via.WEBHOOK if kind == 'webhook' else Via.OTHER


def _person(agent, said: dict) -> OutsidePerson | None:
    key = {'workspace_id': agent.workspace_id, 'via': str(said.get('via') or '')[:20],
           'ref': str(said.get('ref') or '')[:64]}  # fmt: skip
    found = OutsidePerson.objects.filter(**key).select_related('user').first()
    return found or outside_people.record(agent.workspace_id, said)


def fields(turn) -> dict:
    """A usage row's person columns. A channel person never becomes the turn's `sent_by`: they
    are the last of the run's events to name an `invoker` (an app's post after them is no one's)."""
    events = list(turn.events.order_by('id').values_list('source', 'payload'))
    via = _via(turn, events[0][0] if events else None)
    if (who := turn.sent_by) is not None:
        return {'invoked_by': who, 'person': None, 'via': via}
    if inv := next((p['invoker'] for _, p in reversed(events) if p.get('invoker')), None):
        p = _person(turn.agent, inv)
        return {'invoked_by': p and p.user, 'person': p, 'via': str(inv.get('via') or via)[:20]}
    return {'invoked_by': None, 'person': None, 'via': via}


def _user(g):
    """The member a row counts under: its person's link as it stands now, else who sent it."""
    return g['person__user'] if g['person'] else g['invoked_by']


def _key(g):
    """One person across rows: the member, else the outside person; no person splits into rows
    from before tracking (no `via`) and runs nobody started."""
    if user := _user(g):
        return 'member', user
    if g['person']:
        return 'outside', g['person']
    return ('none', True) if g['via'] else ('unknown', False)


def _who(g) -> dict:
    kind = _key(g)[0]
    if kind == 'outside':
        name = (
            g['person__name']
            or g['person__email']
            or (f'{outside_people.via_label(g["person__via"])} user {g["person__ref"]}')
        )
        return {'kind': kind, 'name': name, 'email': g['person__email'],
                'channel': g['person__via'], 'vouched': g['person__vouched']}  # fmt: skip
    return {'kind': kind, 'name': NOBODY if kind == 'none' else UNKNOWN, 'email': '',
            'channel': '', 'vouched': False}  # fmt: skip


def _groups(rows, *extra) -> dict:
    """Usage rows summed per person (`_key`), each with its groups by `extra` as they came."""
    found = rows.values(*PERSON, 'via', *extra).annotate(
        runs=Count('id'), priced=Count('cost_usd'), cost=Sum('cost_usd'),
        input=Sum('input_tokens'), output=Sum('output_tokens'),
    )  # fmt: skip
    users = get_user_model().objects.in_bulk({_user(g) for g in found if _user(g)})
    out = {}
    for g in found:
        k = _key(g)
        p = out.get(k)
        if p is None:
            p = out[k] = {'runs': 0, 'priced': 0, 'cost': Decimal(0), 'input': 0, 'output': 0,
                          'parts': [], **_who(g)}  # fmt: skip
            if k[0] == 'member':
                u = users[k[1]]
                p.update(name=u.get_full_name() or u.username, email=u.email, user_id=u.pk,
                         vouched=True)  # fmt: skip
        for f in ('runs', 'priced', 'input', 'output'):
            p[f] += g[f] or 0
        p['cost'] += g['cost'] or 0
        p['parts'].append(g)
    return out


def _cost(p) -> float | None:
    return float(p['cost']) if p['priced'] else None


def _by_cost(rows: list) -> list:
    return sorted(rows, key=lambda r: -(r['cost_usd'] or 0))


def by_person(rows, viewer_id: int | None = None) -> list:
    """One agent's report: runs, cost and tokens per person, the viewer as You."""
    return _by_cost([
        {'person': 'You' if p.get('user_id') == viewer_id and viewer_id else p['name'],
         'email': p['email'], 'kind': p['kind'], 'via': p['channel'], 'vouched': p['vouched'],
         'runs': p['runs'], 'cost_usd': _cost(p), 'tokens': p['input'] + p['output']}
        for p in _groups(rows).values()
    ])  # fmt: skip


def people(agents, since) -> list:
    """Across `agents`: per person, what they ran since `since`, through what, on which agents."""
    rows = AgentUsage.objects.filter(agent__in=agents, ended_at__gte=since)
    out = []
    for p in _groups(rows, 'agent', 'agent__name').values():
        per = {}
        for g in p['parts']:
            a = per.setdefault(g['agent'], {'agent_id': g['agent'], 'agent_name': g['agent__name'],
                                            'runs': 0, 'priced': 0, 'cost': Decimal(0)})  # fmt: skip
            a['runs'] += g['runs']
            a['priced'] += g['priced']
            a['cost'] += g['cost'] or 0
        out.append({
            'name': p['name'], 'email': p['email'], 'runs': p['runs'], 'cost_usd': _cost(p),
            'via': sorted({g['via'] for g in p['parts'] if g['via']}),
            'input_tokens': p['input'], 'output_tokens': p['output'],
            'agents': _by_cost([{'agent_id': a['agent_id'], 'agent_name': a['agent_name'],
                                 'runs': a['runs'], 'cost_usd': _cost(a)} for a in per.values()]),
        })  # fmt: skip
    return _by_cost(out)
