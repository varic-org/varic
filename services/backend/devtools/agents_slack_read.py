from __future__ import annotations

import logging

from . import agents_slack_text
from .models import AgentEvent

log = logging.getLogger('varic.devtools')


CHANNEL_TTL = 300  # a channel's name and topic, for every message in it for five minutes


def channel_info(conn, channel) -> dict:
    import requests
    from django.core.cache import cache

    from . import agents_slack

    key = f'slack-channel:{conn.pk}:{channel}'
    if (kept := cache.get(key)) is not None:
        return kept
    try:
        info = requests.get('https://slack.com/api/conversations.info', timeout=10,
                            headers={'Authorization': f'Bearer {agents_slack._client(conn).token}'},
                            params={'channel': channel}).json()  # fmt: skip
    except Exception as exc:
        log.warning('slack conversations.info for %s failed: %s', channel, exc)
        return {}
    if found := info.get('channel'):
        cache.set(key, found, CHANNEL_TTL)
    return found or {}


def thread_prefix(conn, event, target, agent, names) -> str:
    from agentbuilder.slack import SlackError

    from . import agents_slack as s

    last = (AgentEvent.objects.filter(agent=agent, source=AgentEvent.Source.SLACK,
                                      payload__channel=target['channel'],
                                      payload__thread_ts=target['thread_ts'])
            .order_by('-id').first())  # fmt: skip
    last = last and last.payload.get('ts')  # read whole: SQLite gives a ts key back as a number
    since = float(last) if last else None
    oldest = last or ''  # a follow-up needs only what came since
    try:
        msgs = s._client(conn).replies(event['channel'], target['thread_ts'],
                                       limit=200 if last else 1000, oldest=oldest)  # fmt: skip
    except SlackError as exc:
        log.warning('slack thread fetch failed: %s', exc)
        return ''
    bot = (conn.public_config or {}).get('bot_user_id')
    lines = [f'- {s._who(conn, m.get("user"), names)}: {" ".join(s.people(conn, s.plain(m.get("text")), names).split())}'
             for m in agents_slack_text.unheard(msgs, event.get('ts'), since, bot)]  # fmt: skip
    if not lines:
        return ''
    title = 'Slack thread so far' if since is None else 'Slack messages since your last turn'
    return f'{title}:\n' + '\n'.join(lines) + '\n\nRequest: '


def router_context(conn, t, event, info) -> list:
    from agentbuilder.slack import SlackError

    from . import agents_slack as s

    channel = event.get('channel') or ''
    name = t.config.get('channel_name') or info.get('name') or channel
    lines = [f'Channel: #{name}']
    if event.get('thread_ts') not in (None, '', event.get('ts')):
        try:
            root = s._client(conn).replies(channel, event['thread_ts'], limit=1)[0]
            said = ' '.join(s.people(conn, s.plain(root.get('text'))).split())[:300]
            lines.append(f'Thread started with: {s._who(conn, root.get("user"), {})}: {said}')
        except (SlackError, IndexError) as exc:
            log.warning('slack thread start fetch failed: %s', exc)
    return lines
