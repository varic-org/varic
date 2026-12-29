"""A finished turn's answer, as its Teams thread gets it. Text goes as Teams Markdown, cut to fit
one message; a table of up to ROWS rows as an Adaptive Card table. Teams has no file upload
here, so bigger data, or a ```csv block, is shown as a code block of its first rows with a
link to the full answer in Varic."""

from __future__ import annotations

import re

from agentbuilder.slack_tables import FENCE, find

from . import agents_teams_tags, teams_client
from .chat_pieces import pieces

LIMIT = 20000  # Teams takes about 28 KB per message; this leaves room for the envelope
SHOWN = 40  # rows of data shown in a code block
HEADING = re.compile(r'^\s*#{1,6}\s+(.+?)\s*#*\s*$')
CARD = 'application/vnd.microsoft.card.adaptive'


def markdown(text: str) -> str:
    """Teams' Markdown: headings become bold lines (Teams draws none in a bot's message)."""
    out, fenced = [], False
    for line in text.split('\n'):
        if line.lstrip().startswith(FENCE):
            fenced = not fenced
        elif not fenced and (m := HEADING.match(line)):
            line = f'**{m[1]}**'
        out.append(line)
    return '\n'.join(out)


def parts(text: str, limit: int = LIMIT) -> list[str]:
    """`text` cut into messages under `limit`, at line ends, a code block closed and reopened
    across a cut."""
    out, cur, fenced = [], '', False
    for line in text.split('\n'):
        while len(line) > limit - 20:
            at = line.rfind(' ', limit // 2, limit - 20) + 1 or limit - 20
            out, cur = _put(out, cur, line[:at], fenced, limit)
            line = line[at:]
        out, cur = _put(out, cur, line, fenced, limit)
        fenced ^= line.count(FENCE) % 2 == 1
    return [p for p in [*out, cur] if p.strip()]


def _put(out, cur, line, fenced, limit):
    if cur and len(cur) + len(line) + 1 > limit - 10:
        out = [*out, cur + f'\n{FENCE}' * fenced]
        cur = f'{FENCE}\n' * fenced
    return out, cur + ('\n' if cur and not cur.endswith('\n') else '') + line


def card(rows: list[list[str]]) -> dict:
    """A Markdown table as an Adaptive Card 1.5 table, its first row the header."""

    def cell(text, head):
        return {'type': 'TableCell', 'items': [{'type': 'TextBlock', 'text': text, 'wrap': True,
                                                **({'weight': 'Bolder'} if head else {})}]}  # fmt: skip

    return {'contentType': CARD, 'content': {
        'type': 'AdaptiveCard', 'version': '1.5',
        '$schema': 'http://adaptivecards.io/schemas/adaptive-card.json',
        'body': [{'type': 'Table', 'firstRowAsHeaders': True,
                  'columns': [{'width': 1} for _ in rows[0]],
                  'rows': [{'type': 'TableRow', 'cells': [cell(c, i == 0) for c in r]}
                           for i, r in enumerate(rows)]}],
    }}  # fmt: skip


def messages(text: str, more_at: str = '') -> list[dict]:
    """The answer as Teams activities, in order. `more_at`: where the full answer is in Varic."""
    out = []
    for piece in pieces(text):
        if not isinstance(piece, str):
            out += [_md(p) for p in parts(_preview(piece[1], more_at))]
            continue
        lines, at = piece.split('\n'), 0
        for start, end, rows in find(lines):
            out += [_md(p) for p in parts(markdown('\n'.join(lines[at:start])))]
            out.append({'attachments': [card(rows)]})
            at = end
        out += [_md(p) for p in parts(markdown('\n'.join(lines[at:])))]
    return out


def _md(text: str) -> dict:
    return {'text': text, 'textFormat': 'markdown'}


def _preview(data: str, more_at: str) -> str:
    rows = data.rstrip('\n').split('\n')
    block = f'{FENCE}\n' + '\n'.join(rows[:SHOWN]) + f'\n{FENCE}'
    shown = f'_First {SHOWN} of {len(rows)} rows._ ' if len(rows) > SHOWN else ''
    link = f'[Full data in Varic]({more_at})' if more_at else 'Full data in the Varic app.'
    return f'{block}\n{shown}{link}'


def send(conn, target: dict, text: str, more_at: str = '') -> None:
    """Post the answer into the thread, piece by piece; a refused piece is logged and the rest
    still goes."""
    try:
        text, tags, _ = agents_teams_tags.resolve(conn, target['conversation'], text)
    except teams_client.TeamsError as exc:
        teams_client.log.warning('teams people could not be read, so nobody is tagged: %s', exc)
        text, tags = agents_teams_tags.TAG.sub('someone', text), []
    for activity in messages(text, more_at):
        try:
            teams_client.send(
                conn, target['conversation'], agents_teams_tags.attach(activity, tags)
            )
        except teams_client.TeamsError as exc:
            teams_client.log.warning('teams post failed: %s', exc)
