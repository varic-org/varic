"""The teams_ agent tools: read the thread or a channel, list channels, find people, read a file
sent in the chat, react, post, and watch a channel -- for a turn, in its workspace's Teams. No
message search: Microsoft has no app-only message search."""

from __future__ import annotations

from . import (
    agents_posts,
    agents_teams,
    agents_teams_files,
    agents_teams_out,
    agents_teams_read,
    agents_teams_tags,
    agents_triggers,
    teams_client,
)
from . import teams_graph as graph
from .models import AgentEvent, AgentTrigger
from .teams_client import TeamsError

READ_TOOLS = frozenset(
    {'teams_read_thread', 'teams_read_channel', 'teams_list_channels', 'teams_find_user',
     'teams_read_file'}
)  # fmt: skip
#: Reaction names the model may use -> the Bot Connector's reaction types.
REACTIONS = {'like': 'like', 'thumbsup': 'like', 'heart': 'heart', 'laugh': 'laugh',
             'surprised': 'surprised', 'sad': 'sad', 'angry': 'angry', 'eyes': teams_client.EYES,
             'check': teams_client.DONE, 'white_check_mark': teams_client.DONE}  # fmt: skip


def thread_of(turn) -> dict:
    return turn.reply_to if (turn.reply_to or {}).get('conversation') else {}


def _all_channels(conn) -> list[tuple[dict, dict]]:
    """(team, channel) for every channel of every team the bot is in."""
    return [(t, c) for t in (conn.public_config or {}).get('teams') or []
            for c in graph.channels(conn, t['id'])]  # fmt: skip


def label(team: dict, channel: dict) -> str:
    return f'{team.get("name") or team["id"]} › {channel["name"]}'


def joined(conn) -> dict[str, str]:
    """{id: "Team › Channel"} of what the bot is in."""
    return {c['id']: label(t, c) for t, c in _all_channels(conn)}


def _channel(conn, given, default: str) -> str:
    """A channel id from what the model gave: an id, "Team › Channel" or a channel's name."""
    given = (given or '').strip().lstrip('#')
    if not given:
        return default
    if given.startswith('19:'):
        if given != default:
            _team(conn, given)
        return given
    named = [c['id'] for t, c in _all_channels(conn)
             if given.lower() in (label(t, c).lower(), c['name'].lower())]  # fmt: skip
    if len(set(named)) > 1:
        raise ValueError(f'Several teams have a channel named {given}: say "Team › Channel".')
    if not named:
        raise ValueError(f'The bot is in no channel named {given}.')
    return named[0]


def _name_of(conn, channel: str) -> str:
    found = next((label(t, c) for t, c in _all_channels(conn) if c['id'] == channel), '')
    return found or channel


def _team(conn, channel: str) -> str:
    team = graph.team_of(conn, channel)
    if not team:
        raise ValueError('That is not a channel of a team the bot is in.')
    return team


def _read(conn, name, args, here: str, root: str) -> str:
    outside = agents_teams_read.OUTSIDE
    if name == 'teams_list_channels':
        lines = [f'{label(t, c)} ({c["id"]})' for t, c in _all_channels(conn)]
        return outside + '\n' + ('\n'.join(lines) or '(none)')
    if name == 'teams_find_user':
        given = str(args.get('name') or '').strip().lstrip('@').lower()
        if not given:
            raise ValueError('Say whose name to look for.')
        people = {p['id']: p for t in (conn.public_config or {}).get('teams') or []
                  for p in graph.members(conn, t['id'])}  # fmt: skip
        found = [' '.join(filter(None, (p['name'], p['email'] and f'<{p["email"]}>',
                                        f'<@{p["id"]}>')))
                 for p in people.values() if given in f'{p["name"]} {p["email"]}'.lower()]  # fmt: skip
        return outside + '\n' + ('\n'.join(found[:10]) or f'Nobody named {given} here.')
    channel = _channel(conn, args.get('channel'), here)
    if not channel:
        raise ValueError('Supply a Teams channel.')
    if name == 'teams_read_thread':
        first = str(args.get('message_id') or '') or (root if channel == here else '')
        if not first:
            raise ValueError('Supply the message_id of the thread’s first post.')
        return agents_teams_read.lines(graph.thread(conn, _team(conn, channel), channel, first))
    limit = max(1, min(int(args.get('limit') or 20), 50))
    newest = graph.channel_messages(conn, _team(conn, channel), channel, limit)
    return agents_teams_read.lines(list(reversed(newest)))


def _said_id(turn) -> str:
    """The Teams message the run answers (the newest, when it answers several)."""
    said = turn.events.filter(source=AgentEvent.Source.TEAMS).order_by('-id').first()
    return said.payload.get('id') or '' if said else ''


def tool(turn, name, args) -> str | dict:
    """Run one Teams tool for `turn` in its workspace. -> what the model reads."""
    conn = agents_teams.for_agent(turn.agent)
    if conn is None:
        raise ValueError('This turn has no Teams connection.')
    conversation = thread_of(turn).get('conversation') or ''
    here, root = conversation.split(';', 1)[0], agents_teams_read.root(conversation)
    try:
        if name == 'teams_read_file':
            return agents_teams_files.read(turn, conn, args.get('file_id'))
        if name in READ_TOOLS:
            return _read(conn, name, args, here if here.startswith('19:') else '', root)
        if not conversation and name != 'teams_post':
            raise ValueError('This turn has no Teams thread.')
        if name in ('teams_watch', 'teams_unwatch'):
            return _watch(turn, conn, _channel(conn, args.get('channel'), here), name, args)
        if name == 'teams_react':
            kind = REACTIONS.get(str(args.get('reaction') or '').strip(':').lower())
            if not kind:
                raise ValueError(f'Use one of: {", ".join(REACTIONS)}.')
            teams_client.react(conn, conversation, str(args.get('message_id') or _said_id(turn)),
                               kind)  # fmt: skip
            return 'Reacted.'
        if name == 'teams_post':
            return _post(turn, conn, conversation, here, args)
    except TeamsError as exc:
        raise ValueError(f'Teams said: {exc}') from None
    raise ValueError(f'No Teams tool named {name}.')


def _post(turn, conn, conversation: str, here: str, args) -> str:
    text = str(args.get('text') or '').strip()
    if not text:
        raise ValueError('Say what to post.')
    given = args.get('channel')  # a listed name is the channel that was picked, even after a rename
    channel = _channel(conn, agents_posts.listed(turn.agent, 'teams', given) or given, here)
    if not channel:
        raise ValueError('Supply a Teams channel.')
    shown, tags, missing = agents_teams_tags.resolve(conn, channel, text)
    if missing:
        raise ValueError(f'Not posted: nobody there is {", ".join(f"<@{m}>" for m in missing)}. '
                         'Find people with teams_find_user, or write the name without a tag.')  # fmt: skip
    if channel == here:
        if turn.settings.get('quiet'):
            raise ValueError('Not posted: this trigger works quietly, with no reply in its thread.')
        if turn.reply_to and not (turn.settings.get('job') or {}).get('quiet'):
            raise ValueError('Not posted: your answer is posted in this thread when you finish, so '
                             'put this message in your answer instead.')  # fmt: skip
        agents_teams_out.send(conn, {'conversation': conversation}, text, '')
        return 'Posted in your thread.'
    asked = '\n\n_Asked in another Teams thread._' if here else ''
    teams_client.post_new(
        conn, channel, agents_teams_tags.attach({'text': f'{shown}{asked}'}, tags)
    )
    return 'Posted.'


def _watch(turn, conn, channel: str, name: str, args) -> str:
    if not channel:
        raise ValueError('Supply a Teams channel.')
    _team(conn, channel)  # one of the bot's channels; never a group chat
    watches = AgentTrigger.objects.filter(
        agent=turn.agent, kind='watch', config__channel_id=channel
    )
    named = _name_of(conn, channel)
    if name == 'teams_unwatch':
        gone = watches.delete()[0]
        return f'Stopped watching {named}.' if gone else f'You were not watching {named}.'
    config = {'channel_id': channel, 'channel_name': named,
              'prompt': str(args.get('job') or '').strip()}  # fmt: skip
    agents_triggers.validate({'agent_id': turn.agent_id, 'kind': 'watch', 'config': config})
    if found := list(watches):  # how it answers there stays as it was set
        for t in found:
            t.config, t.enabled = {**t.config, **config}, True
            t.save(update_fields=['config', 'enabled'])
        return f'Now watching {named} for: {config["prompt"]}.'
    AgentTrigger.objects.create(agent=turn.agent, kind='watch', config=config)
    return f'Watching {named} for: {config["prompt"]}. New messages there come to you.'
