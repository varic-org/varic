"""A finished turn's answer, as its Slack thread gets it: data is a file, never pasted rows.

A ```csv or ```tsv block, and a Markdown table of more than ROWS rows, are taken out of the text
and uploaded into the thread (Slack's external upload: get a URL, send the bytes, complete).
A workspace that cannot take the upload -- an install made before `files:write` -- gets the data
as a code block instead, and the Slack status names the permission to add.
"""

from __future__ import annotations

import json
import logging
import re

from agentbuilder.slack_tables import FENCE, find, to_csv

log = logging.getLogger('varic.devtools')
ROWS = 15
SHOWN = 40  # rows of a refused file shown in the thread instead
_OPEN = re.compile(r'^\s*```\s*(csv|tsv)\s*$', re.I)
_LABEL = re.compile(r'^\s*(?:#{1,6}\s+(.+?)\s*#*|\*{1,2}([^*]+?)\*{1,2}:?)\s*$')


def _slug(label) -> str:
    label = re.sub(r'\.(csv|tsv)\W*$', '', label.strip(), flags=re.I)  # `**days.csv**`: one .csv
    return re.sub(r'[^a-z0-9]+', '-', label.lower()).strip('-')[:40].strip('-') or 'data'


def _head(data, ext) -> str:
    """A file with no label is named after its columns: `date,weekday` → date-weekday."""
    first = data.split('\n', 1)[0].split('\t' if ext == 'tsv' else ',')
    return '-'.join(c.strip().strip('"') for c in first[:4] if c.strip())


def pieces(text) -> list:
    """The answer in order: runs of text (str) and data files ((name, data)), each file where
    its data was. A file is named after the nearest heading or bold label above it, else its
    columns, unique within the answer."""
    lines, out, used = text.split('\n'), [], set()
    big = {start: (end, rows) for start, end, rows in find(lines) if len(rows) - 1 > ROWS}
    label, fenced, i, run = '', False, 0, []

    def put(ext, data):
        nonlocal label, run
        base, k, label = _slug(label or _head(data, ext)), 2, ''  # a label names one file
        got = f'{base}.{ext}'
        while got in used:
            got, k = f'{base}-{k}.{ext}', k + 1
        used.add(got)
        if run:
            out.append('\n'.join(run))
        out.append((got, data))
        run = []

    while i < len(lines):
        line = lines[i]
        if not fenced and (m := _OPEN.match(line)):
            end = next((k for k in range(i + 1, len(lines))
                        if lines[k].lstrip().startswith(FENCE)), len(lines))  # fmt: skip
            if data := ''.join(f'{row}\n' for row in lines[i + 1 : end]).strip('\n'):
                put(m[1].lower(), f'{data}\n')  # empty: Slack refuses length 0
            i = end + 1
            continue
        if not fenced and i in big:
            end, rows = big[i]
            put('csv', to_csv(rows))
            i = end
            continue
        if line.lstrip().startswith(FENCE):
            fenced = not fenced
        elif not fenced and (m := _LABEL.match(line)):
            label = m[1] or m[2]
        run.append(line)
        i += 1
    if run:
        out.append('\n'.join(run))
    return out


def split(text) -> tuple[str, list[tuple[str, str]]]:
    """(the text without its data, [(file name, data)])."""
    got = pieces(text)
    return '\n'.join(p for p in got if isinstance(p, str)), [
        p for p in got if not isinstance(p, str)
    ]


def send(conn, target, text) -> None:
    """Post the answer in the thread in order: each run of text, then the file that follows it;
    a file Slack refuses is posted as a code block."""
    from . import agents_slack, agents_slack_text

    channel, thread = target['channel'], target['thread_ts']
    for piece in pieces(text):
        if isinstance(piece, str):
            posts = agents_slack_text.parts(piece) if piece.strip() else []
        elif upload(conn, channel, thread, *piece):
            continue
        else:
            posts = agents_slack_text.parts(_preview(piece[1]))
        for part in posts:
            agents_slack._say(conn, channel, thread, part)


def _preview(data) -> str:
    """A file Slack refused, as one code block: its first rows only, so it cannot flood the thread."""
    rows = data.rstrip('\n').split('\n')
    head = '\n'.join(rows[:SHOWN])
    more = len(rows) - SHOWN
    note = (
        f'\n_First {SHOWN} of {len(rows)} rows: Slack would not take the file._' if more > 0 else ''
    )
    return f'{FENCE}\n{head}\n{FENCE}{note}'


def upload(conn, channel, thread, name, data) -> bool:
    import requests

    from agentbuilder.slack import SlackError, web_api

    from . import agents_slack

    raw, method = data.encode(), 'files.getUploadURLExternal'
    token = agents_slack._client(conn).token
    try:
        got = web_api(token, method, {'filename': name, 'length': len(raw)})
        method = 'files upload'
        try:
            sent = requests.post(got['upload_url'], data=raw, timeout=30)
        except requests.RequestException:
            sent = None
        if sent is None or sent.status_code != 200:
            raise SlackError('upload_failed')
        method = 'files.completeUploadExternal'
        web_api(token, method, {'files': json.dumps([{'id': got['file_id'], 'title': name}]),
                                'channel_id': channel, 'thread_ts': thread})  # fmt: skip
    except SlackError as exc:
        why = str(exc).split(' ', 1)[0]
        needed = getattr(exc, 'needed', '') or ('files:write' if why == 'missing_scope' else '')
        log.warning('slack %s of %s failed: %s', method, name, why)
        agents_slack.note_problem(conn, method, why, needed)
        return False
    return True
