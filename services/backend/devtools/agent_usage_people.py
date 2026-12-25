"""Who started each run, and usage per person: the app's member, the extension's builder, or the
Slack person who asked (matched to a member by email when exactly one has it)."""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Sum

from .models import AgentEvent, AgentUsage, WorkspaceMembership

Source, Via = AgentEvent.Source, AgentUsage.Via
NOBODY, UNKNOWN = 'Not started by a person', 'Unknown (before tracking)'
VIA = {
    Source.APP: Via.APP, Source.EXTENSION: Via.EXTENSION, Source.SLACK: Via.SLACK,
    Source.SCHEDULE: Via.SCHEDULE, Source.PROACTIVE: Via.SCHEDULE, Source.CHECK: Via.SCHEDULE,
    Source.WEBHOOK: Via.WEBHOOK,
}  # fmt: skip
PERSON = ('invoked_by', 'invoker_email', 'invoker_ref', 'invoker_name')


def _via(turn, first) -> str:
    if first in VIA:
        return VIA[first]
    kind = turn.trigger.kind if turn.trigger_id else ''
    if turn.source == 'ui':
        return Via.APP
    if kind == 'schedule' or turn.origin == 'proactive':
        return Via.SCHEDULE
    return Via.WEBHOOK if kind == 'webhook' else Via.OTHER


def _member(agent, email: str):
    """The one active member of the agent's workspace with this email, proved if it was ever asked
    to be (`api.core_projects._email_verified`); None for none or several."""
    if not email:
        return None
    found = list(get_user_model().objects.filter(
        email__iexact=email, workspace_memberships__workspace_id=agent.workspace_id,
        workspace_memberships__status=WorkspaceMembership.Status.ACTIVE,
    ).exclude(email_verification__isnull=False, email_verification__verified_at__isnull=True)[:2])  # fmt: skip
    return found[0] if len(found) == 1 else None


def fields(turn) -> dict:
    """A usage row's person columns. A Slack person never becomes the turn's `sent_by`: they
    are the last of the run's events to name an `invoker` (an app's post after them is no one's)."""
    events = list(turn.events.order_by('id').values_list('source', 'payload'))
    via = _via(turn, events[0][0] if events else None)
    if (who := turn.sent_by) is not None:
        return {'invoked_by': who, 'invoker_name': who.get_full_name() or who.username,
                'invoker_email': who.email, 'invoker_ref': '', 'via': via}  # fmt: skip
    if inv := next((p['invoker'] for _, p in reversed(events) if p.get('invoker')), None):
        email = str(inv.get('email') or '')[:254]
        return {'invoked_by': _member(turn.agent, email), 'invoker_email': email,
                'invoker_name': str(inv.get('name') or '')[:200],
                'invoker_ref': str(inv.get('ref') or '')[:64], 'via': str(inv.get('via') or via)[:20]}  # fmt: skip
    return {'invoked_by': None, 'invoker_name': '', 'invoker_email': '', 'invoker_ref': '',
            'via': via}  # fmt: skip


def _key(g):
    """One person across rows: their email, else the member, else the Slack id; no person splits
    into rows from before tracking (no `via`) and runs nobody started."""
    if g['invoker_email']:
        return 'email', g['invoker_email'].lower()
    for f in ('invoked_by', 'invoker_ref', 'invoker_name'):
        if g[f]:
            return f, g[f]
    return 'none', bool(g['via'])


def _name(g) -> str:
    if g['invoker_name'] or g['invoker_email']:
        return g['invoker_name'] or g['invoker_email']
    if g['invoker_ref']:
        return f'Slack user {g["invoker_ref"]}'
    return NOBODY if g['via'] else UNKNOWN


def _groups(rows, *extra) -> dict:
    """Usage rows summed per person (`_key`), each with its groups by `extra` as they came."""
    found = rows.values(*PERSON, 'via', *extra).annotate(
        runs=Count('id'), priced=Count('cost_usd'), cost=Sum('cost_usd'),
        input=Sum('input_tokens'), output=Sum('output_tokens'),
    )  # fmt: skip
    users = get_user_model().objects.in_bulk({g['invoked_by'] for g in found if g['invoked_by']})
    out = {}
    for g in found:
        k = _key(g)
        p = out.setdefault(k, {'runs': 0, 'priced': 0, 'cost': Decimal(0), 'input': 0,
                               'output': 0, 'parts': [], 'name': _name(g),
                               'email': g['invoker_email']})  # fmt: skip
        if g['invoked_by'] and 'user_id' not in p:
            u = users[g['invoked_by']]
            p['name'], p['email'], p['user_id'] = u.get_full_name() or u.username, u.email, u.pk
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
         'email': p['email'], 'runs': p['runs'], 'cost_usd': _cost(p),
         'tokens': p['input'] + p['output']}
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
