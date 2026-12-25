"""Files and images sent to a Teams agent. A direct message's file comes with a short-lived download
link that takes no token; an inline image is fetched with the bot's token, which only ever goes to
Microsoft's hosts. A file shared in a channel or group chat lives in SharePoint, which the bot has
no permission to open: the agent is told the file is there and why it cannot open it. Nothing is
uploaded back to Teams."""

from __future__ import annotations

import base64
import html
import logging
import mimetypes
import re
import time
from urllib.parse import unquote, urljoin, urlsplit

import requests
from django.db.models import Q

from . import chat_files, teams_client, teams_graph
from .models import AgentEvent

log = logging.getLogger('varic.devtools')
DOWNLOAD = 'application/vnd.microsoft.teams.file.download.info'
CARDS = ('application/vnd.microsoft.card.', 'application/vnd.microsoft.teams.card.')
MAX_FILES = 5
MAX_BYTES = 10_000_000  # all of one message's files together, as for Slack
HOPS = 3
BUDGET_S = 60  # fetching one message's files, all told
#: Unverified (community reports): Teams keeps a channel post's inline images here.
IMAGE_DOMAINS = ('.asm.skype.com',)
#: A direct message's download link points into the sender's OneDrive, which is SharePoint; the
#: US government clouds' (unverified) match the Bot Connector's .teams.microsoft.us.
LINK_DOMAINS = ('.sharepoint.com', '.sharepoint.us', '.sharepoint-mil.us')
IMG = re.compile(r'<img\b[^>]*?\bsrc="([^"]+)"', re.I)
#: One stored picture, whichever view of it (original, imgo) a message points at.
VIEWS = re.compile(r'/(?:v3/attachments|v1/objects)/([^/?#]+)/views/', re.I)
READER = 'teams_read_file'
SHAREPOINT = ('it was shared in a channel or group chat, where Teams keeps files in SharePoint, and '
              'this bot has no permission to open SharePoint files; ask for it in a direct message '
              'to the bot, or for the text that matters')  # fmt: skip
FOREIGN = 'its address is not a Microsoft file host'
UNKNOWN = 'Teams sent it in a form this bot cannot open'
HOSTED = ('Teams keeps pictures in channel and group chat posts where this bot cannot fetch them; '
          'ask for it in a direct message to the bot')  # fmt: skip
MORE = 'only the first 5 files of a message are taken'


def _host(url: str) -> str:
    return teams_client.https_host(url)


def tokened(url: str) -> bool:
    """The bot's token may go here: the Bot Connector's hosts, or Teams' own image store."""
    host = _host(url)
    return bool(host) and (teams_client.microsoft(url) or host.endswith(IMAGE_DOMAINS))


def linked(url: str) -> bool:
    """Varic may fetch from here at all."""
    host = _host(url)
    return bool(host) and (host.endswith(LINK_DOMAINS) or tokened(url))


def _same(url: str) -> str:
    return (m := VIEWS.search(url)) and m[1] or url


def attachments(activity: dict) -> list[dict]:
    """A message's files as the inbox keeps them: {id, name, type, url, how}, `how` being 'link'
    (fetched with no token), 'bot' (with the bot's token) or '' with `why` it cannot be opened."""
    out, seen, aid = [], set(), activity.get('id') or ''

    def add(name, kind, url, how, why=''):
        if url and _same(url) in seen:
            return
        seen.add(_same(url))
        out.append({'id': f'{aid}.{len(out) + 1}', 'name': name, 'type': kind,
                    'url': url if how else '', 'how': how, 'why': '' if how else why})  # fmt: skip

    def image(url, kind='image/*', name='', why=FOREIGN):
        n = sum(f['type'].startswith('image/') for f in out) + 1
        name = name or f'image-{n}{mimetypes.guess_extension(kind) or ".png"}'
        add(name, kind, url, 'bot' if tokened(url) else '', why)

    for a in activity.get('attachments') or []:
        kind = str(a.get('contentType') or '').lower()
        url, name = str(a.get('contentUrl') or ''), str(a.get('name') or '')
        if kind == DOWNLOAD:
            link = str((a.get('content') or {}).get('downloadUrl') or '')
            name, how = name or 'file', 'link' if linked(link) else ''
            add(name, mimetypes.guess_type(name)[0] or '', link, how, FOREIGN)
        elif kind.startswith('image/'):
            image(url, kind, name)
        elif kind == 'text/html':
            for src in IMG.findall(str(a.get('content') or '')):
                if tokened(src := html.unescape(src)):  # an emoji's picture is on a CDN: not a file
                    image(src)
                elif _host(src) == teams_graph.GRAPH_HOST:  # a channel post's hosted content
                    image(src, why=HOSTED)
        elif not kind.startswith(CARDS) and (name or url):
            name = name or unquote(urlsplit(url).path.rsplit('/', 1)[-1]) or 'file'
            shared = kind == 'reference' or _host(url).endswith(LINK_DOMAINS)
            why = SHAREPOINT if shared else UNKNOWN
            add(name, mimetypes.guess_type(name)[0] or '', url, '', why)
    if len(out) > MAX_FILES:
        rest = {'id': f'{aid}.more', 'name': f'{len(out) - MAX_FILES} more files', 'type': '',
                'url': '', 'how': '', 'why': MORE}  # fmt: skip
        out = [*out[:MAX_FILES], rest]
    return out


def named(files: list[dict]) -> str:
    """The files line of a message as the agent reads it: each with the ID teams_read_file takes,
    or why it cannot be opened."""
    said = [f'{f["name"]} ({f["id"]})' if f['how'] else f'{f["name"]} (cannot be opened: {f["why"]})'
            for f in files]  # fmt: skip
    return f'\n[Files: {", ".join(said)}]' if said else ''


def fetch(conn, f: dict, max_bytes: int, deadline: float = 0) -> tuple[bytes, str]:
    """A file's bytes and the type its host gave, by `deadline` (monotonic). Each redirect must
    stay on an allowed host, and the token rides only to a host it may go to. ValueError when it
    cannot be had."""
    url, deadline = f['url'], deadline or time.monotonic() + BUDGET_S
    for _ in range(HOPS + 1):
        if time.monotonic() > deadline:
            raise ValueError('not given (took too long)')
        if not linked(url):
            raise ValueError(FOREIGN)
        bearer = f['how'] == 'bot' and tokened(url)
        headers = {'Authorization': f'Bearer {teams_client.for_conn(conn)}'} if bearer else {}
        with requests.get(url, headers=headers, timeout=teams_client.TIMEOUT, stream=True,
                          allow_redirects=False) as resp:  # fmt: skip
            if resp.is_redirect:
                url = urljoin(url, resp.headers.get('Location') or '')
                continue
            if resp.status_code != 200:
                raise ValueError(f'not given (HTTP {resp.status_code})')
            if int(resp.headers.get('Content-Length') or 0) > max_bytes:
                raise ValueError('too large')
            data = bytearray()
            for chunk in resp.iter_content(65536):
                if len(data) + len(chunk) > max_bytes:
                    raise ValueError('too large')
                if time.monotonic() > deadline:
                    raise ValueError('not given (took too long)')
                data.extend(chunk)
            return bytes(data), str(resp.headers.get('Content-Type') or '').split(';')[0].lower()
    raise ValueError('not given (too many redirects)')


def files(turn) -> list:
    """The files of the message that started `turn`, for its box: [{name, data, file_id, reader}]
    (base64), or {name, error} for one Varic could not get, with the reason."""
    from . import agents_teams

    said = turn.events.filter(source=AgentEvent.Source.TEAMS).order_by('id').first()
    wanted = said.payload.get('files') or [] if said else []
    conn = wanted and agents_teams.for_agent(turn.agent)
    out, left, deadline = [], MAX_BYTES, time.monotonic() + BUDGET_S
    for f in wanted if conn else []:
        if not f['how']:
            out.append({'name': f['name'], 'error': f['why']})
            continue
        by_id = {'file_id': f['id'], 'reader': READER}
        try:
            raw, _ = fetch(conn, f, left, deadline)
        except Exception as exc:
            log.warning('teams file %s: %s', f['name'], exc)
            out.append({'name': f['name'], 'error': _why(str(exc), left), **by_id})
            continue
        left -= len(raw)
        out.append({'name': f['name'], 'data': base64.b64encode(raw).decode(), **by_id})
    return out


def _why(said: str, left: int) -> str:
    if 'large' in said:
        return 'too large' if left == MAX_BYTES else 'too large for what is left of 10 MB a message'
    return 'not given (took too long)' if 'long' in said else 'not given'


def _find(turn, file_id: str) -> dict | None:
    """A file that came in a Teams message of this chat."""
    events = AgentEvent.objects.filter(
        Q(turn=turn) | Q(turn__agent_id=turn.agent_id, turn__session=turn.session),
        source=AgentEvent.Source.TEAMS, payload__has_key='files',
    ).order_by('-id')  # fmt: skip
    return next((f for e in events for f in e.payload['files'] if f.get('id') == file_id), None)


def read(turn, conn, file_id: str) -> dict:
    """teams_read_file: a file of this chat, extracted like a Slack one and marked untrusted."""
    from .agents_teams_read import OUTSIDE

    f = _find(turn, str(file_id or '').strip())
    if f is None:
        raise ValueError('No Teams file with that ID came in this chat.')
    if not f['how']:
        return chat_files.framed(OUTSIDE, f['name'], f'Cannot be opened: {f["why"]}.')
    try:
        raw, given = fetch(conn, f, chat_files.MAX_BYTES)
    except (ValueError, requests.RequestException, teams_client.TeamsError) as exc:
        why = ('exceeds the 5 MB download limit' if 'large' in str(exc) else
               'Teams no longer gives it (a direct message’s link lasts a short while)')  # fmt: skip
        return chat_files.framed(OUTSIDE, f['name'], f'Skipped: {why}.')
    mime = given if not f['type'] or f['type'].endswith('/*') else f['type']
    label = f'{f["name"]} ({mime or "unknown type"}, {len(raw)} bytes)'
    if mime.startswith('video/'):  # keyframes are cut on the agent's host
        return chat_files.framed(OUTSIDE, label, 'Video attached.', (), base64.b64encode(raw).decode())  # fmt: skip
    if mime.startswith('audio/'):
        return chat_files.framed(OUTSIDE, label, 'Skipped: audio from Teams is not transcribed.')
    try:
        text, images = chat_files.extract(raw, mime, f['name'], '')
    except Exception as exc:
        text, images = str(exc) if str(exc).startswith('Skipped') else f'Skipped: not a readable {mime or "file"}.', []  # fmt: skip
    return chat_files.framed(OUTSIDE, label, text, images)
