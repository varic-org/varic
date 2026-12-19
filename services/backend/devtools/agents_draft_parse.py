"""What the model wrote in a Create via AI turn, taken apart: its prose, and the setup or the
questions in it. Shared by the panel and by the conversation the next turn is sent."""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from typing import NamedTuple

import plans_core

DRAFT_TAG = 'varic-agent-draft'
JSONISH = re.compile(r'"(draft|questions)"\s*:')
EMPTY_FENCE = re.compile(r'```[\w-]*\s*```')
PROTOCOL = r'varic-(?:agent-draft|questions|answers|plan)'
NAMED = re.compile(rf'\b{PROTOCOL}\b')
#: A sentence that opens a block inside a line, as the instructions do, to the end of that line.
ECHO = re.compile(rf'[^.!?\n]*`{{3,}}[ \t]*(?:json[ \t]+)?{PROTOCOL}[^\n]*')
#: Brackets a model leaves around its JSON: an extra closing one, or a doubled pair.
OPENING, CLOSING = re.compile(r'[\s{\[]+$'), re.compile(r'^\s*[}\]][\s}\]]*')
#: Questions answered in a picker of what is connected, not from options alone.
PICKERS = ('repos', 'channel')


class Reply(NamedTuple):
    prose: str
    setup: dict | None  # the setup block: {draft, needs}
    questions: list[dict] | None
    broken: str = ''  # what could not be read: 'setup', 'questions', 'reply' or ''


def parse(raw: str, repos: Collection[str] = ()) -> Reply:
    """`repos`: the connected ones, which a question may offer."""
    reply = _read(raw, repos)
    prose = _plain(reply.prose)
    if reply.prose and not prose and not (reply.setup or reply.questions or reply.broken):
        return reply._replace(prose='', broken='reply')
    return reply._replace(prose=prose)


def _plain(prose: str) -> str:
    """The prose without what is left of a block: one never closed, or an echo of the
    instructions that ask for one."""
    if not NAMED.search(prose):
        return prose
    lines = prose.splitlines()
    for f in reversed([f for f in plans_core.scan_fences(lines) if NAMED.search(f['info'])]):
        del lines[f['start'] : len(lines) if f['end'] is None else f['end'] + 1]
    lines = ECHO.sub('', '\n'.join(lines)).splitlines()
    last = plans_core.scan_fences(lines)[-1:]
    if last and last[0]['end'] is None and not last[0]['info']:  # the closing of one cut above
        del lines[last[0]['start']]
    return '\n'.join(lines).strip()


def _read(raw: str, repos: Collection[str]) -> Reply:
    setup, why = plans_core._fence_json(raw, DRAFT_TAG, terminal=True)
    asked, asked_why = plans_core._fence_json(raw, plans_core.QUESTIONS_TAG, terminal=True)
    prose = plans_core.substitute_fence(raw, DRAFT_TAG, '')
    prose = plans_core.substitute_fence(prose, plans_core.QUESTIONS_TAG, '')
    if why == asked_why == 'absent':
        obj, prose = _bare(raw)
        if obj and 'draft' in obj:
            setup = obj
        elif obj:
            asked, asked_why = obj, ''
    if setup is not None:
        return Reply(prose.strip(), setup, None)
    questions = _shown(asked, repos) if asked else []
    broken = 'setup' if why != 'absent' else ''
    if questions:
        return Reply(prose.strip(), None, questions, broken)
    broken = broken or ('questions' if asked_why != 'absent' else '')
    if JSONISH.search(prose):
        return Reply('', None, None, broken or 'reply')
    return Reply(prose.strip(), None, None, broken)


def _bare(raw: str) -> tuple[dict | None, str]:
    """A block written as plain JSON, bare or in a ```json fence, and the prose around it."""
    decoder = json.JSONDecoder()
    for m in re.finditer(r'\{', raw):
        try:
            obj, end = decoder.raw_decode(raw, m.start())
        except ValueError:
            continue
        if isinstance(obj, dict) and {'draft', 'questions'} & obj.keys():
            before, after = OPENING.sub('', raw[: m.start()]), CLOSING.sub('', raw[end:])
            return obj, EMPTY_FENCE.sub('', f'{before}\n{after}')
    return None, raw


def _id(value) -> str:
    return str(value).strip() if type(value) in (str, int) else ''


def _options(value) -> list[dict]:
    """A question's options that say something, with only text in them."""
    found = [o for o in value if isinstance(o, dict)] if isinstance(value, list) else []
    return [{**o, 'id': _id(o.get('id')),
             'evidence': o['evidence'] if isinstance(o.get('evidence'), str) else ''}
            for o in found if isinstance(o.get('label'), str)]  # fmt: skip


def _picker(q: dict, repos: Collection[str]) -> str:
    """The picker that answers it, or '': the one it names, or repos when that is all it offers."""
    if q.get('kind') in PICKERS:
        return q['kind']
    return (
        'repos' if q['options'] and all(o['label'].strip() in repos for o in q['options']) else ''
    )


def _picked_from(kind: str, q: dict, repos: Collection[str]) -> dict | None:
    """A picker's question. Its options are only suggestions: connected repos, never channels."""
    if not q['text'].strip():
        return None
    offered = {o['label'].strip(): o for o in reversed(q['options']) if kind == 'repos'}
    names = [n for n in reversed(offered) if n in repos][: plans_core.MAX_OPTIONS]
    options = [{'id': plans_core._OPTION_IDS[i], 'label': n, 'recommended': bool(offered[n].get('recommended')),
                'evidence': offered[n]['evidence'].strip()} for i, n in enumerate(names)]  # fmt: skip
    return {'id': q['id'], 'text': q['text'].strip(), 'multi': kind == 'repos', 'options': options,
            'kind': kind}  # fmt: skip


def _choice(q: dict) -> dict | None:
    """A question answered from its options. A recommendation needs no reason here; two on a
    question with one answer contradict each other."""
    fence = f'```{plans_core.QUESTIONS_TAG}\n{json.dumps({"questions": [q]})}\n```'
    block = plans_core.parse_questions_fence(fence)[0]
    if block is None:
        return None
    one = block['questions'][0]
    said = [bool(o.get('recommended')) for o in q['options']]
    for o, yes in zip(one['options'], said, strict=True):
        o['recommended'] = yes and (one['multi'] or sum(said) == 1)
    return one


def _shown(block: dict, repos: Collection[str]) -> list[dict]:
    """The block's questions the chat can show, each judged alone: a bad one is left out."""
    asked = block.get('questions')
    kept: list[dict] = []
    taken: set[str] = set()
    for i, q in enumerate(asked if isinstance(asked, list) else []):
        if not isinstance(q, dict) or not isinstance(q.get('text'), str):
            continue
        # Its place in the whole block names it, as it would with every question kept; two with one
        # id are told apart, the same way each time the reply is read, so answers match.
        q = {**q, 'id': _id(q.get('id')) or f'q{i + 1}', 'options': _options(q.get('options'))}
        base, n = q['id'], 1
        while q['id'] in taken:
            n += 1
            q['id'] = f'{base}-{n}'
        kind = _picker(q, repos)
        if one := _picked_from(kind, q, repos) if kind else _choice(q):
            taken.add(q['id'])
            kept.append(one)
    return kept[: plans_core.MAX_QUESTIONS]


def picks(text: str) -> dict[str, dict]:
    """What the pickers' answers in a message chose, by question id: `repos`, full names, or
    `channel`, an (id, name) pair."""
    found = {}
    block = plans_core._fence_json(text, plans_core.ANSWERS_TAG)[0] or {}
    for a in block['answers'] if isinstance(block.get('answers'), list) else []:
        if not isinstance(a, dict):
            continue
        repos, channel = a.get('repos'), a.get('channel')
        if isinstance(repos, list) and (names := [r for r in repos if isinstance(r, str) and r]):
            found[_id(a.get('id'))] = {'repos': names}
        elif isinstance(channel, dict) and (cid := _id(channel.get('id'))):
            found[_id(a.get('id'))] = {'channel': (cid, _id(channel.get('name')))}
    return found
