"""The Slack and Teams channels an agent posts in without asking (`Agent.posts_to`), and which of
those apps a run that talks in no thread of theirs may post to. Any other channel asks on the box
(`agents_core.posts`)."""

from __future__ import annotations

from django.db import transaction

from agents_core import posts
from core import release

from . import chat_channels
from .models import Agent

MOST = 50
SHAPE = 'posts_to is a list of channels, each {app, id, name}.'
# The first release whose box asks before a post in an unlisted channel. An older one would post
# anywhere unasked, so its runs are not offered these tools.
POSTS_SINCE = release.parse('3.0.1-uat.4')


def box_knows(box) -> bool:
    if box is None or box.this_computer:
        return True
    got = release.parse(box.agent_version)
    return got is None or got >= POSTS_SINCE


def connection(agent, app):
    row = chat_channels.registry()[app]
    return row.connection(agent.project, agent.workspace)


def validate(agent, value) -> list[dict]:
    """The setting to save. A channel new to the agent must be one the bot is in; one it had
    stays, so a later save works while Slack or Teams is unreachable."""
    apps = chat_channels.registry()
    if not isinstance(value, list) or any(
        not isinstance(p, dict) or p.get('app') not in apps or not isinstance(p.get('id'), str)
        for p in value
    ):
        raise ValueError(SHAPE)
    had = {(p['app'], p['id']): p for p in agent.posts_to or []}
    out, there = {}, {}
    for p in value:
        key = app, channel = p['app'], p['id']
        if key in had:
            out[key] = had[key]
            continue
        if app not in there:
            conn = connection(agent, app)
            if conn is None:
                raise ValueError(f'{apps[app].name} is not connected here.')
            there[app] = apps[app].joined(conn)
        if channel not in there[app]:
            raise ValueError(f'The bot is not in that {apps[app].name} channel.')
        out[key] = {'app': app, 'id': channel, 'name': there[app][channel]}
    if len(out) > MOST:
        raise ValueError(f'An agent posts in at most {MOST} channels.')
    return list(out.values())


def _names(app, channels: dict[str, str]) -> dict[str, str]:
    """{how a channel may be written: its id}. The channel of a `team › channel` alone only when one has it."""
    out = {posts.said(app, i): i for i in channels}
    out.update({posts.said(app, name): i for i, name in channels.items() if name})
    bare = [(posts.said(app, n.rsplit('›', 1)[-1]), i) for i, n in channels.items() if n]
    for name, i in bare:
        if [b for b, _ in bare].count(name) == 1:
            out.setdefault(name, i)
    return out


def _listed(agent, app) -> dict[str, str]:
    mine = [p for p in agent.posts_to or [] if p['app'] == app]
    return _names(app, {p['id']: p['name'] for p in mine})


def listed(agent, app, given) -> str:
    """The id of the listed channel `given` names, '' when it is not on the list."""
    return _listed(agent, app).get(posts.said(app, given), '') if given else ''


def rules(agent) -> list[dict]:
    """The list as the box's allow rules, to go after the person's own."""
    from agents_core import rules as agent_rules

    return [
        rule
        for app in chat_channels.registry()
        for name in _listed(agent, app)
        for rule in agent_rules.allows([f'{posts.KIND}{app}:{name}'])
    ]


def apps(turn, box, chat) -> list[str]:
    """The connected chat apps this run may post to besides the one it talks in (`chat`). A
    scheduled check only looks and suggests."""
    if turn.origin == 'proactive' or not box_knows(box):
        return []
    return [
        app
        for app in chat_channels.registry()
        if not (chat and chat.id == app) and connection(turn.agent, app)
    ]


def brief(agent, sends: list[str], chat) -> str:
    """What the run is told of where it can post."""
    rows = chat_channels.registry()
    known = [*sends, *([chat.id] if chat else [])]
    names = [f'{posts.label(p["app"], p["name"])} in {rows[p["app"]].name}'
             for p in agent.posts_to or [] if p['app'] in known]  # fmt: skip
    said = []
    if sends:
        where = ' and '.join(rows[app].name for app in sends)
        said.append(
            f'You can post in {where} channels with {" and ".join(f"{a}_post" for a in sends)}. '
            'Post only when your job or the person says to, in short messages, the point first. '
            'Your final answer is kept in the Varic app and posted nowhere.'
            if not chat
            else f'You can also post in {where} channels, when your job or the person says to.'
        )
    if names:
        said.append(f'You may post in these without a go-ahead: {", ".join(names)}.')
    return ' '.join(said)


def add(agent_id: int, app: str, channel: str) -> None:
    """Lists the channel an "always" was given for. One the bot is not in is left out: the post
    itself says so in the run."""
    agent = Agent.objects.select_related('project', 'workspace').filter(pk=agent_id).first()
    conn = agent and connection(agent, app)
    if not conn:
        return
    there = chat_channels.registry()[app].joined(conn)
    found = _names(app, there).get(posts.said(app, channel))
    if not found:
        return
    with transaction.atomic():
        agent = Agent.objects.select_for_update().get(pk=agent_id)
        now = agent.posts_to or []
        if len(now) >= MOST or any(p['app'] == app and p['id'] == found for p in now):
            return
        agent.posts_to = [*now, {'app': app, 'id': found, 'name': there[found]}]
        agent.save(update_fields=['posts_to', 'updated_at'])
