"""Markdown tables for Slack, which draws none: found outside code fences, rendered as an aligned
monospace block, or written out as CSV for a file."""

from __future__ import annotations

import csv
import io
import re
import unicodedata

FENCE = '```'
_SEP = re.compile(r'^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$')
_NUM = re.compile(r'^[-+]?[\d,]*\.?\d+%?$')
_INLINE = (
    (re.compile(r'\[([^\]]+)\]\([^)]*\)'), r'\1'),
    (re.compile(r'`([^`]*)`'), r'\1'),
    (re.compile(r'\*\*(.+?)\*\*'), r'\1'),
    (re.compile(r'__(.+?)__'), r'\1'),
    (re.compile(r'~~(.+?)~~'), r'\1'),
    (re.compile(r'(?<!\w)\*(\S.*?)\*(?!\w)'), r'\1'),
)


def _cells(line) -> list[str]:
    line = line.strip()
    line = line[1:] if line.startswith('|') else line
    line = line[:-1] if line.endswith('|') and not line.endswith('\\|') else line
    out = []
    for cell in re.split(r'(?<!\\)\|', line):
        cell = cell.strip().replace('\\|', '|')
        for pattern, keep in _INLINE:
            cell = pattern.sub(keep, cell)
        out.append(cell)
    return out


def find(lines) -> list[tuple[int, int, list[list[str]]]]:
    """Each table outside a fence: (header index, index past its last row, rows with the header
    first, every row cut or padded to the header's width)."""
    found, fenced, i = [], False, 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith(FENCE):
            fenced = not fenced
        elif (
            not fenced
            and '|' in line
            and i + 1 < len(lines)
            and _SEP.match(lines[i + 1])
            and len(_cells(lines[i + 1])) == len(head := _cells(line))
        ):  # a prose line with a pipe over a `---` rule is no table: the widths must agree
            j = i + 2
            while j < len(lines) and '|' in lines[j] and not lines[j].lstrip().startswith(FENCE):
                j += 1
            rows = [head] + [(_cells(r) + [''] * len(head))[: len(head)] for r in lines[i + 2 : j]]
            found.append((i, j, rows))
            i = j
            continue
        i += 1
    return found


def _width(cell) -> int:
    """Columns a cell takes in Slack's monospace: a wide (CJK) character takes two."""
    return sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in cell)


def block(rows) -> str:
    """Rows as an aligned code block: a numeric column right-aligned, the header ruled off."""
    widths = [max(_width(r[c]) for r in rows) for c in range(len(rows[0]))]
    right = [all(_NUM.match(r[c]) for r in rows[1:] if r[c]) for c in range(len(widths))]

    def line(cells):
        padded = []
        for cell, w, r in zip(cells, widths, right, strict=True):
            pad = ' ' * (w - _width(cell))
            padded.append(pad + cell if r else cell + pad)
        return '  '.join(padded).rstrip()

    rule = '  '.join('-' * w for w in widths)
    return '\n'.join([FENCE, line(rows[0]), rule, *map(line, rows[1:]), FENCE])


def render(text) -> str:
    """Every table outside a fence as an aligned block; everything else as it was."""
    lines = text.split('\n')
    for start, end, rows in reversed(find(lines)):
        lines[start:end] = [block(rows)]
    return '\n'.join(lines)


def to_csv(rows) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator='\n').writerows(rows)
    return out.getvalue()
