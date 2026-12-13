import base64
import logging

from . import agents_inbox_keys as keys

log = logging.getLogger('varic.devtools')

KEEP = (None, 'file_share', 'thread_broadcast')
MAX_FILES = 5
MAX_BYTES = 10_000_000


def inbound(event, team) -> tuple[str, dict, str] | None:
    """('mention' or 'message', the parsed body, its event key), or None."""
    got = _parse(event, team)
    if got is None:
        return None
    kind, body = got
    return kind, body, keys.slack(kind, team, body['channel'], body['ts'], body.get('edited_from'))


def _parse(event, team) -> tuple[str, dict] | None:
    msg, sub = event, event.get('subtype')
    if sub == 'message_changed':
        new, old = event.get('message') or {}, event.get('previous_message') or {}
        if new.get('bot_id') or new.get('subtype') not in KEEP or not new.get('user'):
            return None  # a bot's edit, a deleted parent (tombstone)
        if new.get('text') == old.get('text'):
            return None  # an unfurl
        msg = {**new, 'channel': event.get('channel'), 'files': []}
        msg['edited_from'] = old.get('text') or ''
    elif event.get('bot_id') or sub not in KEEP:
        return None
    dm = event.get('channel_type') == 'im'
    body = {'team_id': team, 'channel': msg.get('channel') or '', 'ts': msg.get('ts') or '',
            'thread_ts': msg.get('thread_ts') or msg.get('ts'), 'user': msg.get('user'),
            'text': msg.get('text') or '', 'dm': dm,
            'files': [{k: f.get(k) for k in ('id', 'name', 'mimetype', 'size', 'url_private')}
                      for f in (msg.get('files') or [])[:MAX_FILES] if f.get('id') or f.get('url_private')]}  # fmt: skip
    if 'edited_from' in msg:
        return 'message', {**body, 'edited_from': msg['edited_from']}
    return ('mention' if dm or event.get('type') == 'app_mention' else 'message'), body


def _id(f) -> dict:
    return {'file_id': f['id']} if f.get('id') else {}


def files(turn) -> list:
    """The files of the message that started `turn`, fetched with the bot token: [{name, data}]
    (base64), or {name, error} for one Slack would not give."""
    from . import agents_slack

    said = turn.events.filter(source='slack').order_by('id').first()
    wanted = said.payload.get('files') or [] if said else []
    conn = wanted and agents_slack.for_agent(turn.agent)
    out, left = [], MAX_BYTES
    for f in wanted if conn else []:
        name = str(f.get('name') or 'file')
        try:
            raw = agents_slack._client(conn).download(f['url_private'], max_bytes=left)
            left -= len(raw)
            out.append({'name': name, 'data': base64.b64encode(raw).decode(), **_id(f)})
        except Exception as exc:
            log.warning('slack file %s: %s', name, exc)
            out.append(
                {
                    'name': name,
                    'error': 'too large' if 'large' in str(exc) else 'not given',
                    **_id(f),
                }
            )
    return out
