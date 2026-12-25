"""A finished answer cut into what a chat app shows: runs of text, and data files where its data
was -- a ```csv or ```tsv block, or a Markdown table of more than ROWS rows. Each chat app's
provider renders the pieces its own way. A leaf: imports nothing of the agents family."""

from __future__ import annotations

import re

from agentbuilder.slack_tables import FENCE, find, to_csv

SILENT = 'I gave no answer to a message that needed one. Ask again, or put it another way.'
ROWS = 15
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
