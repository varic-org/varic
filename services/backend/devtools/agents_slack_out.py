"""A finished turn's answer, as its Slack thread gets it: data is a file, never pasted rows.

A ```csv or ```tsv block, and a Markdown table of more than ROWS rows, are taken out of the text
and uploaded into the thread (Slack's external upload: get a URL, send the bytes, complete).
A workspace that cannot take the upload -- an install made before `files:write` -- gets the data
as a code block instead, and the Slack status names the permission to add.
"""

from __future__ import annotations

import json
import logging

from agentbuilder.slack_tables import FENCE

from .chat_pieces import ROWS, pieces, split  # noqa: F401

log = logging.getLogger('varic.devtools')
SHOWN = 40  # rows of a refused file shown in the thread instead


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
