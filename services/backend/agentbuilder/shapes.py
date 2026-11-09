"""Declared output shapes — the contract half of GENERIC_AGENT_STEPS_PLAN primitive A.

A skill says what it hands back as a list of `"field"` / `"field:type"` strings. A name
ending in `[]` is a list. The FIRST such entry is the primary container, and the plain
entries after it describe one of its items; any later `[]` entry is a separate top-level
list. No container means the fields are the top-level object.

    ['groups[]', 'name', 'files:text[]', 'rationale', 'left_out[]:text']
        -> {"groups": [{"name": ..., "files": ..., "rationale": ...}], "left_out": [...]}

    ['body:markdown']            -> {"body": ...}

Strings rather than objects with a name key, on purpose: the cross-plane lockstep test
compares the two default-skill lists by regex-scanning for name literals, and a field
carrying one would be captured as if it were a skill's.

Enforcement is prompt + brace-balanced parse + ONE retry rather than a tool call — see
each engine's AgentExec. The prompt+parser pair is the pattern already proven twice
in-tree (`review.parse_review`, `_parse_item_labels`).

THIS FILE IS BYTE-PINNED ACROSS BOTH PLANES. `services/backend/agentbuilder/shapes.py`
must be identical to it, and a test asserts the sha256 of the two. The shape language is
the contract between a skill and every step downstream of it; two planes reading it
differently would not look broken, they would quietly agree on a shape neither engine
actually implements. Change one, change both, in the same commit.
"""

from __future__ import annotations

import json

FINDINGS_KEY = 'findings[]'


class ShapeError(ValueError):
    """The model's reply did not satisfy the declared shape."""


def parse_fields(fields):
    """(container, item_fields, extra_lists, scalars) for a declared shape."""
    container, item, extras, scalars = None, [], [], []
    for raw in fields or []:
        name, _, typ = str(raw).partition(':')
        name, typ = name.strip(), typ.strip()
        if name.endswith('[]'):
            key = name[:-2]
            if container is None and not scalars:
                container = key
            else:
                extras.append((key, typ))
        elif container is None:
            scalars.append((name, typ))
        else:
            item.append((name, typ))
    return container, item, extras, scalars


def skeleton(fields) -> str:
    """The JSON shape to show the model — types as hints, never as prose."""
    container, item, extras, scalars = parse_fields(fields)

    def obj(pairs):
        return '{' + ', '.join(f'"{n}": <{t or "text"}>' for n, t in pairs) + '}'

    parts = []
    if container:
        parts.append(f'"{container}": [{obj(item) if item else "<item>"}, …]')
    for n, t in scalars:
        parts.append(f'"{n}": <{t or "text"}>')
    for n, t in extras:
        parts.append(f'"{n}": [<{t or "text"}>, …]')
    return '{' + ', '.join(parts) + '}'


def contract_text(fields) -> str:
    """The instruction appended to a shaped step's prompt."""
    return (
        'Reply with STRICT JSON only — no prose, no code fence, no commentary — '
        'matching exactly this shape:\n'
        f'{skeleton(fields)}\n'
        'Every key shown is required. Use an empty list rather than omitting a list. '
        'If you cannot answer, still return the shape with empty values.'
    )


def _balanced(raw: str, start: int):
    """The balanced {...} beginning at `start`, or None if it never closes."""
    depth, in_str, esc = 0, False, False
    for i in range(start, len(raw)):
        c = raw[i]
        if in_str:
            if esc:
                esc = False
            elif c == '\\':
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return raw[start : i + 1]
    return None


def _json_span(raw: str):
    """The first balanced {...} in a reply THAT IS ACTUALLY A JSON OBJECT. Mirrors
    review._json_span so a chatty model (fence, preamble, trailing apology) is salvaged
    rather than failing the step.

    "First brace" was not enough, and the failure is common rather than exotic: a model
    that writes a sentence before its JSON, about code it just read, writes braces in that
    sentence. A debug step quoting `f'{tenant_id}:{cart_id}:{digest(body)}'` in its
    preamble handed the parser `{tenant_id}` — balanced, unparseable, and fatal after the
    retry, which reproduced it. Two of three real runs died there while the third, whose
    preamble happened to mention no code, went green. So every candidate brace is tried in
    order and the first one that yields an OBJECT wins; the first balanced span is kept as
    the fallback so an unparseable reply still reports the model's own mess rather than
    "no JSON object".
    """
    span = raw.find('{')
    first = None
    while span >= 0:
        got = _balanced(raw, span)
        if got is not None:
            if first is None:
                first = got
            try:
                if isinstance(json.loads(got), dict):
                    return got
            except Exception:
                pass
        span = raw.find('{', span + 1)
    return first


def parse(raw: str, fields) -> dict:
    """Parse a shaped reply, or raise ShapeError naming what was wrong.

    The error text carries the MODEL'S OWN WORDS when it refused, rather than a JSON
    decoder message — a step that failed because the model declined must say so.
    """
    span = _json_span(raw or '')
    if span is None:
        snippet = (raw or '').strip().replace('\n', ' ')[:300]
        raise ShapeError(f'the model returned no JSON object: {snippet!r}')
    try:
        got = json.loads(span)
    except Exception as exc:
        raise ShapeError(f'the model returned unparseable JSON ({exc})')
    if not isinstance(got, dict):
        raise ShapeError('the model returned JSON that is not an object')

    container, _item, extras, scalars = parse_fields(fields)
    missing = []
    if container:
        if not isinstance(got.get(container), list):
            missing.append(f'{container} (a list)')
    for n, _t in scalars:
        if n not in got:
            missing.append(n)
    for n, _t in extras:
        if n in got and not isinstance(got[n], list):
            missing.append(f'{n} (a list)')
        got.setdefault(n, [])
    if missing:
        raise ShapeError('the reply is missing: ' + ', '.join(missing))
    return got
