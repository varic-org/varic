"""Code split across argv items after `-c` / `-e` (2026-12-17): the agent sent
`... manage.py shell -c from django.test import Client; ...` as many items, Django answered
`unrecognized arguments`, and three of those spent the step's tries. Caught before it runs, said
as the one fix, and given back its shell call; a run that got through is told the same.

Conservative on purpose: `sh -c 'script' arg0 arg1` and `python -c 'code' arg` are legal, so the
items after the code must look like pieces of it, not like arguments.
"""

from __future__ import annotations

import json
import os
import re

_SHELLS = frozenset('sh bash zsh dash ksh'.split())
_PYTHONS = re.compile(r'python(\d(\.\d+)?)?$')
_FLAGS = {'node': ('-e', '--eval', '-p', '--print'), 'ruby': ('-e',), 'perl': ('-e', '-E')}
_SQL = frozenset('select insert update delete create drop alter truncate grant with'.split())

#: What a separate argument never holds but a piece of code does, per language.
_PIECES = {
    'shell': (';', '&&', '||', '|', '\n', '`', '$('),
    'python': (';', '(', ')', '\n'),
    'script': (';', '(', ')', '{', '}', '=', '"', "'", '\n'),
    'sql': (';', '(', ')', ',', '=', '*', "'", '\n'),
}
_TRAILING = {'shell': (';', '&&', '||', '|', '\\'), 'script': ('(', '{', ',', '=', '+', ';')}
_ERRORS = ('unrecognized arguments:', 'error: unexpected argument', 'unrecognized option')


def _code_flag(tokens: list) -> tuple[int, str]:
    """`(index of the code flag, language)` of the first program in `tokens` handed code, or
    (-1, '') -- the program may sit anywhere (`docker compose run ... python3 -c`)."""
    for i, tok in enumerate(tokens):
        name = os.path.basename(tok)
        if tok.endswith('manage.py') and tokens[i + 1 : i + 2] == ['shell']:
            for j in range(i + 2, len(tokens)):
                if tokens[j] in ('-c', '--command'):
                    return j, 'python'
        elif name == 'psql':
            for j in range(i + 1, len(tokens)):
                if tokens[j] in ('-c', '--command'):
                    return j, 'sql'
        elif name in _SHELLS or _PYTHONS.match(name) or name in _FLAGS:
            for j in range(i + 1, len(tokens)):
                flag = tokens[j]
                if not flag.startswith('-'):
                    break
                if name in _SHELLS and re.fullmatch(r'-[a-z]*c', flag):
                    return j, 'shell'
                if name not in _SHELLS and flag in _FLAGS.get(name, ('-c',)):
                    return j, 'python' if _PYTHONS.match(name) else 'script'
    return -1, ''


def _items(tokens: list, at: int) -> list:
    """The items after the code flag, up to the next flag."""
    out = []
    for t in tokens[at + 1 :]:
        if t.startswith('-') and out:
            break
        out.append(t)
    return out


def _compiles(code: str) -> bool:
    try:
        compile(code, '<c>', 'exec')
    except (SyntaxError, ValueError):
        return False
    return True


def _split(lang: str, items: list) -> bool:
    if len(items) < 2:
        return False
    first, rest = items[0], items[1:]
    if any(p in t for t in rest for p in _PIECES[lang]):
        return True
    if lang == 'python':
        return not _compiles(first) and _compiles(' '.join(items))
    if lang == 'sql':
        return first.lower() in _SQL
    return first.rstrip().endswith(_TRAILING[lang])


def _fix(tokens: list, at: int, items: list) -> str:
    whole = [*tokens[: at + 1], ' '.join(items), *tokens[at + 1 + len(items) :]]
    return (
        f'the code after `{tokens[at]}` must be ONE argv item; you passed {len(items)} items. '
        f'Resend it as {json.dumps(whole)}'
    )


def before(argv: list) -> str:
    """Why this argv is not run as sent, or '' -- code split into many items."""
    tokens = [str(a) for a in argv]
    at, lang = _code_flag(tokens)
    if at < 0 or not _split(lang, items := _items(tokens, at)):
        return ''
    return f'varic did not run this (it does not count as a try): {_fix(tokens, at, items)}.'


def after(argv: list, output: str) -> str:
    """The same fix for a run that got through and failed on its extra arguments, or ''."""
    tokens = [str(a) for a in argv]
    at, _ = _code_flag(tokens)
    items = _items(tokens, at) if at >= 0 else []
    if len(items) < 2 or not any(e in output for e in _ERRORS):
        return ''
    return f'\n\nVARIC: {_fix(tokens, at, items)}.'
