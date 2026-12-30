"""The inbox's Teams resolver: which trigger a Teams message starts, with Slack's rules. A mention
(or a direct message) goes to the thread's agent, else a mention or router trigger of the
channel; a plain channel message to `match` triggers whose words it has and, for a new post,
`watch` triggers the decision model says it matters to. Nothing else starts anything, and no model
is asked unless a watch trigger is listening there."""

from __future__ import annotations

from agents_core import routing

from . import agents_inbox as inbox
from . import agents_router, agents_teams, teams_client
from .models import Agent, AgentTurn


def resolve(event) -> inbox.Addressed:
    body = event.payload
    conn = agents_teams.for_tenant(body.get('tenant'))
    if conn is None:
        raise inbox.Drop('No Teams connection here takes it.')
    to = (on_mention if body.get('tagged') else on_message)(conn, body)
    if to is None:
        raise inbox.Drop('No agent takes this message.')
    return to


def winner(found):
    """A router when one caught it (it picks among agents), else the newest trigger."""
    routers = [t for t in found if t.kind == 'router']
    return max(routers or found, key=lambda t: t.pk)


def on_mention(conn, body) -> inbox.Addressed | None:
    channel = body.get('channel') or ''
    found = agents_teams.triggers(conn, channel, ['mention', 'router'])
    if to := agents_teams.to_thread_agent(conn, body, found):
        return to
    if not found and not body.get('dm'):
        found = agents_teams.triggers(conn, channel, ['watch', 'match'])
    if not found:
        return None
    t = winner(found)
    return (_route if t.kind == 'router' else agents_teams.address)(conn, t, body)


def on_message(conn, body) -> inbox.Addressed | None:
    text = body.get('text') or ''

    def says(t):
        return any(w.lower() in text.lower() for w in t.config.get('words') or [] if w)

    channel = body.get('channel') or ''
    hit = [t for t in agents_teams.triggers(conn, channel, ['match']) if says(t)]
    if to := agents_teams.to_thread_agent(conn, body, hit):
        return to
    if body.get('top') and (watching := agents_teams.triggers(conn, channel, ['watch'])):
        first = watching[0].agent  # a workspace's agents share its outside access
        agents_teams.admit(conn, first, body, agents_teams.claim(conn, body, first))
        hit += [t for t in watching
                if (says(t) or not t.config.get('only_words')) and worth(t, text)]  # fmt: skip
    return agents_teams.address(conn, winner(hit), body) if hit else None


def worth(t, text) -> bool:
    """The decision model's say on whether a new post needs a watcher; with none, every post does."""
    from . import decide

    project, workspace = t.agent.project, t.agent.workspace
    if not decide.which(project, workspace)[0]:
        return True
    try:
        sure = decide.predicate(project, f'Does this Teams message need attention from someone '
                                f'watching the channel for: {t.config.get("prompt") or "anything"}?',
                                {'message': text[:4000]}, workspace)  # fmt: skip
    except ValueError:
        return True
    return sure >= 0.5


def _route(conn, t, body) -> inbox.Addressed:
    target = {'conversation': body.get('conversation') or ''}
    routes = t.config.get('routes') or []
    taken = (AgentTurn.objects.filter(agent_id__in=[r['agent_id'] for r in routes], reply_to=target)
             .select_related('agent').first())  # fmt: skip
    if taken:
        return agents_teams.address(conn, t, body, agent=taken.agent)
    agents_teams.admit(conn, t.agent, body, agents_teams.claim(conn, body, t.agent))
    context = [f'Channel: {t.config.get("channel_name") or body.get("channel") or ""}']
    try:
        pick = agents_router.classify(t.agent, t.config, body.get('text') or '', context)
    except Exception as exc:
        teams_client.say(conn, target['conversation'], f'I could not pick an agent: {exc}')
        raise inbox.Drop(f'The router could not pick an agent: {exc}') from None
    if pick['agent_id'] is None:
        teams_client.say(conn, target['conversation'], routing.ask_text(routes))
        raise inbox.Drop('The router asked which agent is meant.')
    agent = Agent.objects.filter(pk=pick['agent_id'], workspace_id=t.agent.workspace_id).first()
    if agent is None:
        raise inbox.Drop('The router picked an agent that is gone.')
    return agents_teams.address(conn, t, body, agent=agent)
