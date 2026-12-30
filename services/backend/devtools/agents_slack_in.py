import base64
import logging

from . import agents_inbox_keys as keys
from . import agents_slack_apps, agents_slack_blocks

log = logging.getLogger('varic.devtools')

KEEP = (None, 'file_share', 'thread_broadcast')
APP_KEEP = (None, 'bot_message', 'file_share')
MAX_FILES = 5
MAX_BYTES = 10_000_000


def inbound(event, team, heard_by='') -> tuple[str, dict, str] | None:
    """('mention' or 'message', the parsed body, its event key), or None. `heard_by`: the Slack
    app the event was sent to. Another app's post has `app`, and one key however it came: Slack
    sends a post that mentions the bot as a message and as a mention."""
    if agents_slack_apps.from_app(event):
        body = _app_post(event, team, heard_by)
        return body and ('message', body, keys.slack('app', team, body['channel'], body['ts']))
    got = _parse(event, team)
    if got is None:
        return None
    kind, body = got
    return kind, body, keys.slack(kind, team, body['channel'], body['ts'], body.get('edited_from'))


def _parse(event, team) -> tuple[str, dict] | None:
    msg, sub = event, event.get('subtype')
    if sub == 'message_changed':
        new, old = event.get('message') or {}, event.get('previous_message') or {}
        if agents_slack_apps.from_app(new) or new.get('subtype') not in KEEP or not new.get('user'):
            return None  # an app's edit, a deleted parent (tombstone)
        if new.get('text') == old.get('text'):
            return None  # an unfurl
        msg = {**new, 'channel': event.get('channel'), 'files': []}
        msg['edited_from'] = old.get('text') or ''
    elif sub not in KEEP:
        return None
    dm = event.get('channel_type') == 'im'
    body = {'team_id': team, 'channel': msg.get('channel') or '', 'ts': msg.get('ts') or '',
            'thread_ts': msg.get('thread_ts') or msg.get('ts'), 'user': msg.get('user'),
            'user_team': msg.get('user_team') or msg.get('source_team') or '',
            'text': msg.get('text') or '', 'dm': dm,
            'files': _files(msg)}  # fmt: skip
    if 'edited_from' in msg:
        return 'message', {**body, 'edited_from': msg['edited_from']}
    return ('mention' if dm or event.get('type') == 'app_mention' else 'message'), body


def _app_post(event, team, heard_by) -> dict | None:
    """A new top-level channel post by another app; None for anything else an app does (a thread
    reply, an edit, a direct message) and for a post by the app that heard it, Varic's own."""
    channel, ts = event.get('channel') or '', event.get('ts') or ''
    if event.get('subtype') not in APP_KEEP or event.get('thread_ts') not in (None, '', ts):
        return None
    if event.get('channel_type') in ('im', 'mpim') or channel.startswith('D'):
        return None
    app = {**agents_slack_apps.who(event), 'heard_by': heard_by}
    if heard_by and app['app_id'] == heard_by:
        return None
    body = {'team_id': team, 'channel': channel, 'ts': ts, 'thread_ts': ts, 'user': None,
            'text': agents_slack_blocks.text_of(event), 'dm': False, 'files': _files(event),
            'app': app}  # fmt: skip
    return body if ts and (body['text'] or body['files']) else None


def _files(msg) -> list:
    return [{k: f.get(k) for k in ('id', 'name', 'mimetype', 'size', 'url_private')}
            for f in (msg.get('files') or [])[:MAX_FILES] if f.get('id') or f.get('url_private')]  # fmt: skip


def _id(f) -> dict:
    return {'file_id': f['id'], 'reader': 'slack_read_file'} if f.get('id') else {}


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
