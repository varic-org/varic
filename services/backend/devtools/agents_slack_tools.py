from __future__ import annotations

from . import (
    agents_posts,
    agents_slack_files,
    agents_slack_read,
    agents_slack_text,
    agents_triggers,
)
from .agents_slack import _api, _channel_name, for_agent
from .models import AgentTrigger

READ_TOOLS = frozenset(
    {
        'slack_read_thread',
        'slack_read_channel',
        'slack_list_channels',
        'slack_user_info',
        'slack_get_permalink',
        'slack_read_file',
        'slack_search',
    }
)


def search_token(conn):
    if not conn:
        return None
    secret = conn.secret_config or {}
    if 'search:read' in (secret.get('user_scopes') or '').split(','):
        return secret.get('user_token')
    return None


def _joined(conn, types='public_channel,private_channel'):
    """{id: name} of what the bot is in. A type the app lacks the scope for (DMs on an older
    install) is skipped; it only fails when every type does."""
    joined, failed = {}, []
    for kind in types.split(','):
        cursor = ''
        try:
            for _ in range(20):
                page = _api(conn, 'users.conversations', types=kind, limit=200, cursor=cursor)
                joined.update((c['id'], c.get('name') or c['id']) for c in page.get('channels', []))
                cursor = (page.get('response_metadata') or {}).get('next_cursor')
                if not cursor:
                    break
        except ValueError as exc:
            failed.append(exc)
    if len(failed) == len(types.split(',')):
        raise failed[0]
    return joined


def _channel(conn, given, default):
    given = (given or '').strip().lstrip('#')
    if not given:
        return default
    if given[:1] in 'CGD' and given.isalnum() and given.isupper():
        return given
    for channel, name in _joined(conn).items():
        if name == given:
            return channel
    raise ValueError(f'The bot is not in a channel named #{given}.')


def _post_channel(turn, conn, given, here):
    """The channel a post goes to: the run's own, or one the bot is in. A name on the agent's list
    is the channel that was picked, even after a rename."""
    channel = agents_posts.listed(turn.agent, 'slack', given) or _channel(conn, given, here)
    if not channel:
        raise ValueError('Supply a Slack channel.')
    if channel != here and channel not in _joined(conn):
        raise ValueError('The bot is not in that Slack channel.')
    return channel


def _read(conn, name, args, here, thread):
    from agentbuilder.slack import web_api

    outside = agents_slack_read.OUTSIDE
    if name == 'slack_list_channels':
        lines = [f'#{label} ({channel})' for channel, label in _joined(conn).items()]
        return outside + '\n' + ('\n'.join(lines) or '(none)')
    if name == 'slack_user_info':
        user = _api(conn, 'users.info', user=args['user'])['user']
        profile = user.get('profile') or {}
        return f'{outside}\n{user.get("id")} {profile.get("display_name") or user.get("real_name") or user.get("name")}'
    if name == 'slack_read_file':
        joined = _joined(conn, 'public_channel,private_channel,im,mpim')
        return agents_slack_files.read(conn, args['file_id'], joined)
    if name == 'slack_search':
        token = search_token(conn)
        if not token:
            raise ValueError('Slack search requires an installed user token with search:read.')
        joined = _joined(conn, 'public_channel,private_channel,im,mpim')
        result = web_api(token, 'search.messages', {'query': args['query'], 'count': 20})
        matches = result.get('messages', {}).get('matches', [])
        text = '\n'.join(
            f'[{m.get("ts")}] {m.get("permalink", "")} {m.get("text", "")}'
            for m in matches
            if (m.get('channel') or {}).get('id') in joined
        )
        return f'{outside}\n{text[:8000] or "(no accessible matches)"}'
    channel = _channel(conn, args.get('channel'), here)
    if not channel:
        raise ValueError('Supply a Slack channel.')
    if name == 'slack_read_thread':
        ts = args.get('ts') or args.get('thread_ts') or thread
        if not ts:
            raise ValueError('Supply a Slack thread timestamp.')
        messages, cursor = agents_slack_read.thread_page(conn, channel, ts)
        omitted = '\n(Slack returned more thread pages.)' if cursor else ''
        return agents_slack_read.message_lines(conn, channel, messages) + omitted
    if name == 'slack_get_permalink':
        if channel not in _joined(conn, 'public_channel,private_channel,im,mpim'):
            raise ValueError('The app is not a member of that Slack conversation.')
        return _api(
            conn, 'chat.getPermalink', channel=channel, message_ts=args.get('ts') or thread
        )['permalink']
    extra = {key: args[key] for key in ('oldest', 'latest', 'cursor') if args.get(key)}
    if args.get('before'):
        extra.setdefault('latest', args['before'])
    limit = max(1, min(int(args.get('limit') or 20), 100))
    page = _api(conn, 'conversations.history', channel=channel, limit=limit, **extra)
    text = agents_slack_read.message_lines(conn, channel, page.get('messages', []))
    cursor = (page.get('response_metadata') or {}).get('next_cursor')
    return text + (f'\nNext cursor: {cursor}' if cursor else '')


def thread_of(turn) -> dict:
    """The Slack thread a turn answers, or, typed in the app into a chat that began in Slack,
    that chat's thread (its tools reach it; its answer stays in the app)."""
    return turn.reply_to or turn.settings.get('slack_thread') or {}


def _said_ts(turn):
    """The Slack message the run answers (the newest, when it answers several)."""
    said = turn.events.filter(source='slack').order_by('-id').first()
    return said and said.payload.get('ts')


def tool(turn, name, args) -> str | dict:
    """Run one Slack tool for `turn` in its project's workspace. -> what the model reads."""
    target = thread_of(turn)
    conn = for_agent(turn.agent)
    if conn is None:
        raise ValueError('This turn has no Slack connection.')
    here, thread = target.get('channel'), target.get('thread_ts')
    if name in READ_TOOLS:
        return _read(conn, name, args, here, thread)
    if name == 'slack_find_user':
        return _find_user(conn, str(args.get('name') or '').strip().lstrip('@').lower())
    if not here and name != 'slack_post':
        raise ValueError('This turn has no Slack thread.')
    if name == 'slack_react':
        channel = _channel(conn, args.get('channel'), here)
        emoji = str(args.get('emoji') or '').strip(':')
        _api(
            conn,
            'reactions.add',
            channel=channel,
            timestamp=args.get('ts') or _said_ts(turn) or thread,
            name=emoji,
        )
        return f'Reacted :{emoji}:.'
    if name == 'slack_post':
        text = str(args.get('text') or '').strip()
        if not text:
            raise ValueError('Say what to post.')
        channel = _post_channel(turn, conn, args.get('channel'), here)
        if channel == here:
            if turn.settings.get('quiet'):
                raise ValueError(
                    'Not posted: this trigger works quietly, with no reply in its thread.'
                )
            if turn.reply_to and not (turn.settings.get('job') or {}).get('quiet'):
                raise ValueError(
                    'Not posted: your answer is posted in this thread when you finish, so put '
                    'this message in your answer instead.'
                )
            for part in agents_slack_text.parts(text):
                _api(conn, 'chat.postMessage', channel=here, text=part, thread_ts=thread)
            return 'Posted in your thread.'
        body = agents_slack_text.parts(text)
        if here:
            asked = _api(conn, 'chat.getPermalink', channel=here, message_ts=thread)
            body[-1] += f'\n_asked in <{asked.get("permalink", "")}|this thread>_'
        for part in body:
            _api(conn, 'chat.postMessage', channel=channel, text=part)
        return 'Posted.'
    if name in ('slack_watch', 'slack_unwatch'):
        return _watch(turn, conn, _channel(conn, args.get('channel'), here), name, args)
    raise ValueError(f'No Slack tool named {name}.')


def _find_user(conn, given) -> str:
    if not given:
        raise ValueError('Say whose name to look for.')
    found, cursor = [], None
    while len(found) < 10:
        page = _api(conn, 'users.list', limit=200, **({'cursor': cursor} if cursor else {}))
        for u in page.get('members', []):
            p = u.get('profile', {})
            names = [u.get('name', ''), u.get('real_name', ''), p.get('display_name', '')]
            if not (u.get('deleted') or u.get('is_bot')) and any(given in n.lower() for n in names):
                found.append(f'{p.get("display_name") or u.get("real_name") or u["name"]} '
                             f'({u.get("real_name") or u["name"]}) <@{u["id"]}>')  # fmt: skip
        cursor = (page.get('response_metadata') or {}).get('next_cursor')
        if not cursor:
            break
    return '\n'.join(found[:10]) or f'Nobody named {given} here.'


def _watch(turn, conn, channel, name, args) -> str:
    watches = AgentTrigger.objects.filter(
        agent=turn.agent, kind='watch', config__channel_id=channel
    )
    label = '#' + _channel_name(conn, channel)
    if name == 'slack_unwatch':
        return (
            f'Stopped watching {label}.'
            if watches.delete()[0]
            else f'You were not watching {label}.'
        )
    config = {
        'channel_id': channel,
        'channel_name': label[1:],
        'prompt': str(args.get('job') or '').strip(),
    }
    agents_triggers.validate({'agent_id': turn.agent_id, 'kind': 'watch', 'config': config})
    if found := list(watches):  # how it answers there stays as it was set
        for t in found:
            t.config, t.enabled = {**t.config, **config}, True
            t.save(update_fields=['config', 'enabled'])
        return f'Now watching {label} for: {config["prompt"]}.'
    AgentTrigger.objects.create(agent=turn.agent, kind='watch', config=config)
    return f'Watching {label} for: {config["prompt"]}. New messages there come to you.'
