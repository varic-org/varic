"""Which issue-key patterns are kept: only those whose match time has a real bound.

Python's `re` backtracks, and a pattern is matched against every branch, title and commit head
a workspace makes, so a pattern is kept only when it is written in a small grammar:

    atoms        a literal, `.`, an escape (`\\d \\w \\s`, `\\-`, …), a class `[...]`, or a group
                 `(...)` / `(?:...)` of alternatives made of unquantified atoms (no nesting)
    quantifiers  `? * + {m} {m,} {m,n}` (n ≤ 100), on an atom that is not a group
    anchors      `^ $ \\b \\B \\A \\Z`; top-level `|` between such sequences

and, the rule that makes the bound, two repeated atoms that can match the same character are
always split by a required atom neither can match. So `[A-Z]+-\\d+` is kept (`-` splits them),
and `\\d+5\\d+`, `.*.*`, `a?a?…` and every quantified group are not. Each repeated atom then ends
where the next required character says, which keeps a match polynomial in a name's length.

Django-free.
"""

from __future__ import annotations

import re

MAX_REPEAT = 100
_CHARS = [chr(c) for c in range(256)]
_REFUSED_ESCAPES = set('123456789gkpPNux')


class Unbounded(ValueError):
    pass


def _class_end(p: str, i: int) -> int:
    j = i + 1
    if j < len(p) and p[j] == '^':
        j += 1
    if j < len(p) and p[j] == ']':
        j += 1
    while j < len(p) and p[j] != ']':
        if p[j] == '[':
            raise Unbounded('a class inside a class')
        j += 2 if p[j] == '\\' else 1
    if j >= len(p):
        raise Unbounded('an unclosed class')
    return j + 1


def _atom(p: str, i: int) -> tuple[str, int]:
    """The atom at `i`: its source and where it ends."""
    c = p[i]
    if c == '\\':
        if i + 1 >= len(p) or p[i + 1] in _REFUSED_ESCAPES:
            raise Unbounded('a back-reference or an escape it cannot read')
        return p[i : i + 2], i + 2
    if c == '[':
        end = _class_end(p, i)
        return p[i:end], end
    if c in '*+?{':
        raise Unbounded('a quantifier with nothing to repeat')
    if c in ')|':
        raise Unbounded('an empty alternative')
    return c, i + 1


def _quantifier(p: str, i: int) -> tuple[int, int | None, int]:
    """`(min, max, end)` of the quantifier at `i`; `(1, 1, i)` when there is none."""
    if i >= len(p):
        return 1, 1, i
    c = p[i]
    if c in '*+?':
        (lo, hi), end = {'*': (0, None), '+': (1, None), '?': (0, 1)}[c], i + 1
    elif c == '{' and (m := re.match(r'\{(\d+)(,(\d*))?\}', p[i:])):
        lo = int(m.group(1))
        hi = lo if m.group(2) is None else (int(m.group(3)) if m.group(3) else None)
        if lo > MAX_REPEAT or (hi is not None and (hi > MAX_REPEAT or hi < lo)):
            raise Unbounded(f'a repeat over {MAX_REPEAT}')
        end = i + len(m.group(0))
    else:
        return 1, 1, i
    if end < len(p) and p[end] in '?+':
        end += 1
    if end < len(p) and p[end] in '*+?{':
        raise Unbounded('a quantifier on a quantifier')
    return lo, hi, end


def _chars(source: str) -> frozenset:
    rx = re.compile(source, re.DOTALL)
    return frozenset(c for c in _CHARS if rx.fullmatch(c))


def _group(p: str, i: int) -> tuple[str, int]:
    start = i + (3 if p.startswith('(?:', i) else 1)
    if p.startswith('(?', i) and not p.startswith('(?:', i):
        raise Unbounded('a look-around or a named group')
    j = start
    while j < len(p) and p[j] != ')':
        if p[j] == '(':
            raise Unbounded('a group inside a group')
        if p[j] == '|':
            j += 1
            continue
        _, j = _atom(p, j)
        if _quantifier(p, j)[2] != j:
            raise Unbounded('a quantifier inside a group')
    if j >= len(p):
        raise Unbounded('an unclosed group')
    return p[i : j + 1], j + 1


def _sequence(p: str, i: int) -> tuple[list, int]:
    """[(chars, repeated)] up to a top-level `|` or the end."""
    out = []
    while i < len(p) and p[i] != '|':
        if p[i] in '^$':
            i += 1
            continue
        if p.startswith(('\\b', '\\B', '\\A', '\\Z'), i):
            i += 2
            continue
        if p[i] == '(':
            source, i = _group(p, i)
            if _quantifier(p, i)[2] != i:
                raise Unbounded('a repeated group')
            out.append((_chars(source), False))
            continue
        if p[i] == ')':
            raise Unbounded('an unopened group')
        source, i = _atom(p, i)
        lo, hi, i = _quantifier(p, i)
        out.append((_chars(source), lo != hi))
    return out, i


def _split(atoms: list) -> None:
    for a, (seen, repeated) in enumerate(atoms):
        if not repeated:
            continue
        for chars, again in atoms[a + 1 :]:
            if not again and not (chars & seen):
                break
            if again and chars & seen:
                raise Unbounded('two repeats that can match the same text with nothing between')


def check(pattern: str) -> None:
    """Raises `Unbounded` saying why `pattern` has no bound in this grammar."""
    i = 0
    while True:
        atoms, i = _sequence(pattern, i)
        _split(atoms)
        if i >= len(pattern):
            return
        i += 1
