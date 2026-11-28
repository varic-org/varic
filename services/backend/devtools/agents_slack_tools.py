from __future__ import annotations

from . import agents_slack_text, agents_triggers
from .agents_slack import PERSON, _api, _channel_name, _name, for_agent, plain
from .models import AgentTrigger

CAP = 8000


def _channel(conn, given, default):
    given = (given or '').strip().lstrip('#')
    if not given:
        return default
    if given[:1] in 'CGD' and given.isalnum() and given.isupper():
        return given
    for c in _api(conn, 'users.conversations', types='public_channel,private_channel',
                  limit=1000).get('channels', []):  # fmt: skip
        if c['name'] == given:
            return c['id']
    raise ValueError(f'The bot is not in a channel named #{given}.')


def _lines(conn, msgs):
    names = {}

    def who(m):
        if m.get('bot_profile') or m.get('username'):
            return (m.get('bot_profile') or {}).get('name') or m['username']
        uid = m.get('user', '')
        return f'{_name(conn, uid, names)} <@{uid}>' if uid else '?'

    out = []
    for m in msgs:
        replies = f' ({m["reply_count"]} replies)' if m.get('reply_count') else ''
        text = PERSON.sub(lambda p: f'{_name(conn, p[1], names)} <@{p[1]}>', plain(m.get('text')))
        out.append(f'[{m.get("ts")}] {who(m)}: {text}{replies}')
    text = '\n'.join(out) or '(no messages)'
    return text if len(text) <= CAP else text[:CAP] + '\n… (cut; page back with before)'


def thread_of(turn) -> dict:
    """The Slack thread a turn answers, or, typed in the app into a chat that began in Slack,
    that chat's thread (its tools reach it; its answer stays in the app)."""
    return turn.reply_to or turn.settings.get('slack_thread') or {}


def _said_ts(turn):
    """The Slack message the run answers (the newest, when it answers several)."""
    said = turn.events.filter(source='slack').order_by('-id').first()
    return said and said.payload.get('ts')


def tool(turn, name, args) -> str:
    """Run one Slack tool for `turn` in its project's workspace. -> what the model reads."""
    target = thread_of(turn)
    conn = for_agent(turn.agent)
    if conn is None or not target.get('channel'):
        raise ValueError('This turn has no Slack connection.')
    here, thread = target['channel'], target['thread_ts']
    if name == 'slack_read_thread':
        channel = _channel(conn, args.get('channel'), here)
        ts = args.get('thread_ts') or thread
        msgs = _api(conn, 'conversations.replies', channel=channel, ts=ts, limit=200)['messages']
        return _lines(conn, msgs)
    if name == 'slack_read_channel':
        channel = _channel(conn, args.get('channel'), here)
        limit = max(1, min(int(args.get('limit') or 20), 100))
        extra = {'latest': args['before']} if args.get('before') else {}
        msgs = _api(conn, 'conversations.history', channel=channel, limit=limit, **extra)[
            'messages'
        ]
        return _lines(conn, msgs)
    if name == 'slack_list_channels':
        rows = _api(conn, 'users.conversations', types='public_channel,private_channel', limit=1000)
        return '\n'.join(f'#{c["name"]} ({c["id"]})' for c in rows.get('channels', [])) or '(none)'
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
        channel = _channel(conn, args.get('channel'), here)
        if channel == here:
            if turn.reply_to and not (turn.settings.get('job') or {}).get('quiet'):
                raise ValueError(
                    'Not posted: your answer is posted in this thread when you finish, so put '
                    'this message in your answer instead.'
                )
            for part in agents_slack_text.parts(text):
                _api(conn, 'chat.postMessage', channel=here, text=part, thread_ts=thread)
            return 'Posted in your thread.'
        link = _api(conn, 'chat.getPermalink', channel=here, message_ts=thread).get('permalink', '')
        body = agents_slack_text.parts(text)
        body[-1] += f'\n_{turn.agent.name}, asked in <{link}|this thread>_'
        for part in body:
            _api(conn, 'chat.postMessage', channel=channel, text=part)
        return 'Posted.'
    if name == 'slack_find_user':
        return _find_user(conn, str(args.get('name') or '').strip().lstrip('@').lower())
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
    if watches.update(config=config, enabled=True):
        return f'Now watching {label} for: {config["prompt"]}.'
    AgentTrigger.objects.create(agent=turn.agent, kind='watch', config=config)
    return f'Watching {label} for: {config["prompt"]}. New messages there come to you.'
