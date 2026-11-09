"""The three catalog calls asked for IN THE PROMPT, for a server with no tool-calling wire
(GENERAL_CHAT_SPLIT_PLAN §2 "Any model", Phase 2c).

THE CASE. The connect probe records `no-tools` for a server that hands a model's tool call
back as ordinary text — measured on a real Ollama Anthropic shim, 2026-09-15. Those are the
smallest, most self-hosted boxes, which is to say the exact case behind "it should run on
any model, even open weight". Until this, such a server had the whole catalog withdrawn
SILENTLY: no tools offered, and nothing said to the model or to the person.

SO THE PROTOCOL IS PROSE. The same three meta-tools, described in the system text, asked for
as one fenced JSON object; varic parses the block, runs it through `catalog.run` — the same
door every other dialect uses, so a source cannot be reached by a second route with second
rules — and sends the result back as the next message. One shape for all three calls,
`{"call": …, "args": {…}}`, because a model that has to remember three envelope shapes
gets one of them wrong.

ONE CORRECTIVE RETRY, NEVER TWO. A malformed block earns exactly one reply naming the
shape; if the next reply is malformed too the turn answers plainly and the account SAYS the
protocol was not followed. Retrying forever on a model that cannot produce JSON burns the
whole round budget to reach the same plain answer, and hides the reason.

AND NEVER SILENTLY DROP A CALL. A block that parses is dispatched even when it names a tool
that does not exist — `catalog.run` answers that with the names that do, which is a result
the model can act on. A bare object with no fence is dispatched too: a small model that
forgot the fence has still asked.
"""

import json
import re

from . import catalog

#: What the account calls this path. The absent key means the native one.
NAME = 'prompted'

#: Why it was taken, as the person reads it. Said once, here, so the brief the model reads
#: and the account the person reads cannot give two reasons for one decision.
WHY = 'this server cannot emit tool calls, so the sources were asked for in the prompt'

#: And what it means when the model could not hold up its end.
NOT_FOLLOWED = 'the model did not answer with a usable call block, so no source was consulted'

#: The protocol's opening words — its own marker, so a test can ask whether a turn was
#: briefed for it without matching a fence the base prompt already contains.
MARKER = 'THIS SERVER CANNOT RUN TOOL CALLS'

_EXAMPLE = '{"call": "sources", "args": {}}'

_SHAPES = (
    ('sources', '{"call": "sources", "args": {}}'),
    ('source_tools', '{"call": "source_tools", "args": {"source": "NAME"}}'),
    (
        'source_call',
        '{"call": "source_call", "args": {"source": "NAME", "tool": "NAME", "args": {}}}',
    ),
)

_DB_SHAPE = '{"call": "query_database", "args": {"connection": "NAME", "sql": "SELECT …"}}'
_DB_EXAMPLE = '{"call": "query_database", "args": {"connection": "NAME", "sql": "SELECT 1"}}'

_OUT_SHAPE = (
    '{"call": "write_output", "args": {"name": "FILE", "media_type": "TYPE", '
    '"content": "the whole file"}}'
)
_OUT_EXAMPLE = '{"call": "write_output", "args": {"name": "rows.csv", "media_type": "text/csv", "content": "a,b\\n1,2\\n"}}'

_CORRECTION = (
    'That was not a call I could read. A call is ONE fenced block and nothing else:\n\n'
    '```json\n{example}\n```\n\n'
    '`call` must be exactly {names}, and `args` must be a JSON object. Send it again '
    'in that shape — or, if you do not need one, answer the question now in plain prose with '
    'no fenced block. This is the only correction you will get.'
)


def _correction(runtime, database, outputs=None):
    """The one retry's wording, naming THIS turn's calls. A correction that lists a call the
    turn does not have is a correction that teaches the model a wrong shape — and the example
    has to be a call it can actually make, so a databases-only turn is shown that one."""
    from integrations.database import chat_tool

    from .. import outputs as chat_out

    names = list(catalog.NAMES) if runtime is not None else []
    if database is not None and database.any():
        names.append(chat_tool.NAME)
    if outputs is not None:
        names.append(chat_out.NAME)
    example = _EXAMPLE
    if runtime is None:
        example = _DB_EXAMPLE if (database is not None and database.any()) else _OUT_EXAMPLE
    return _CORRECTION.format(example=example, names=_listed(names))


_RESULT = (
    'RESULT of {call}:\n\n{out}\n\n'
    'Ask for another call in the same shape, or write your answer to the person now in '
    'plain prose with no fenced block.'
)

# A fenced block, whatever its info string. GREEDY to the closing fence and never to the
# first `}`: `source_call` is the one call of the three that nests, so a non-greedy body
# truncates exactly the call that matters.
_FENCE = re.compile(r'```[A-Za-z0-9_+-]*[ \t]*\r?\n(.*?)```', re.DOTALL)
#: A fence the model opened and never closed — the same reply, one token short.
_UNCLOSED = re.compile(r'^```[A-Za-z0-9_+-]*[ \t]*\r?\n', re.MULTILINE)


def protocol(databases=False, sources=True, outputs=False):
    """The system text that IS the contract — names, shapes, and how to stop.

    The per-tool descriptions are `catalog`'s and `chat_tool.SPEC`'s own. A second wording
    written here is how the native path and this one end up promising the model different
    things.

    IT DESCRIBES WHAT THIS TURN HAS, and nothing else. A project with only a database is
    told one shape, not four — three calls about servers it has not connected are three
    ways for a small model to spend its rounds discovering there is nothing there.
    """
    shapes = list(_SHAPES) if sources else []
    described = {spec['name']: spec['description'] for spec in catalog.catalog_tools(None)}
    if databases:
        from integrations.database import chat_tool

        shapes.append((chat_tool.NAME, _DB_SHAPE))
        described[chat_tool.NAME] = chat_tool.SPEC['description']
    if outputs:
        from .. import outputs as chat_out

        shapes.append((chat_out.NAME, _OUT_SHAPE))
        described[chat_out.NAME] = chat_out.SPEC['description']
    calls = _listed([name for name, _shape in shapes])
    opening = _EXAMPLE if sources else (_DB_EXAMPLE if databases else _OUT_EXAMPLE)
    lines = [
        MARKER + ', so you ask for one IN YOUR REPLY. To make a call, answer with '
        'NOTHING BUT one fenced JSON block:',
        '```json\n' + opening + '\n```',
        f'The {_count(len(shapes))} call{"" if len(shapes) == 1 else "s"} you have, and '
        'there are no others:',
        '\n\n'.join(f'{shape}\n    {described[name]}' for name, shape in shapes),
        'RULES. One block per reply, nothing around it. `call` is ' + calls + ', '
        'and `args` is always an object. I run the call and reply with its result; then ask '
        'for another or answer. WHEN YOU ARE READY TO ANSWER THE PERSON, write ordinary '
        'prose with no fenced block — a reply carrying a block is never shown to them, so '
        'never put your answer in one.',
    ]
    return '\n\n'.join(lines)


def _count(n):
    return ('one', 'two', 'three', 'four')[n - 1] if 1 <= n <= 4 else str(n)


def _listed(names):
    """`\u0060a\u0060`, or `one of \u0060a\u0060, \u0060b\u0060` — "one of" in front of a single name
    reads as though a choice were being withheld."""
    quoted = [f'`{name}`' for name in names]
    return quoted[0] if len(quoted) == 1 else 'one of ' + ', '.join(quoted)


def state():
    """One turn's protocol state. `corrected` spends the single retry; `followed` is what
    the account reports."""
    return {'corrected': False, 'followed': True}


def note(target, reason=WHY, followed=True):
    """Record on the TURN'S OWN OBJECT which way this went, so `facts.account` reads it off
    the same thing `facts.brief` was built from and the two cannot disagree.

    `target` is the `SourcesRuntime`, or the `Databases` when the project's only connection
    is a database — both carry `note_protocol`, because a databases-only turn on a no-tools
    server took the prompted path just as surely and its reader deserves the same line.
    """
    if target is None:
        return
    target.note_protocol(NAME, reason, followed=followed)


def follow_up(runtime, text, state, database=None, outputs=None):
    """What to send the model BACK for this reply, or None when the turn is over.

    Three answers, and the difference between them is the whole state machine: a call's
    RESULT, one CORRECTION, or nothing — which means the reply was the answer.
    """
    parsed, malformed = _parse(text or '')
    if malformed:
        if state['corrected']:
            state['followed'] = False
            note(runtime if runtime is not None else database, NOT_FOLLOWED, followed=False)
            return None
        state['corrected'] = True
        return _correction(runtime, database, outputs)
    if parsed is None:
        return None
    name, args = parsed
    out, _is_error = _dispatch(runtime, database, name, args, outputs)
    return _RESULT.format(call=name, out=out)


def _dispatch(runtime, database, name, args, outputs=None):
    """One parsed call, through THE SAME door its native twin uses — `catalog.run` for a
    source, `Databases.run` for the database tool. A second execution path here is how a
    prompted turn ends up with different caps, a different log and a different account from
    a native one on the same question.

    A call this turn does not have is answered by NAMING the ones it does, never raised:
    the model picked the word out of prose it may have paraphrased, and the list is what
    lets it correct itself in the next round.
    """
    from integrations.database import chat_tool

    from .. import outputs as chat_out

    has_db = database is not None and database.any()
    if name == chat_tool.NAME:
        if not has_db:
            return _no_such(name, runtime, has_db, outputs), True
        return database.run(args)
    if name == chat_out.NAME:
        if outputs is None:
            return _no_such(name, runtime, has_db, outputs), True
        return outputs.run(args)
    if runtime is None or name not in catalog.NAMES:
        return _no_such(name, runtime, has_db, outputs), True
    return catalog.run(runtime, name, args)


def _no_such(name, runtime, has_db, outputs=None):
    from integrations.database import chat_tool

    from .. import outputs as chat_out

    have = [
        *(catalog.NAMES if runtime is not None else ()),
        *([chat_tool.NAME] if has_db else ()),
        *([chat_out.NAME] if outputs is not None else ()),
    ]
    listed = ', '.join(have) or 'none'
    return f'{name} is not a call this turn has. These are: {listed}.'


def _parse(text):
    """`((name, args) | None, malformed)` for one reply.

    MALFORMED IS NARROW ON PURPOSE. A chat about code answers with fences all day, so only
    a fenced body that opens with `{` counts as an attempt at a call; anything else is
    prose and ends the turn. A bare object outside a fence is accepted when it parses,
    because a model that forgot the fence still asked.
    """
    body = _fenced(text)
    if body:
        try:
            loaded = json.loads(body)
        except ValueError:
            return None, True
        return _shape(loaded)
    bare = text.strip()
    if bare.startswith('{') and bare.endswith('}'):
        try:
            return _shape(json.loads(bare))
        except ValueError:
            return None, False
    return None, False


def _fenced(text):
    """The first fenced body that opens with `{`, or ''."""
    for body in _FENCE.findall(text):
        if body.strip().startswith('{'):
            return body.strip()
    opened = _UNCLOSED.split(text, maxsplit=1)
    tail = opened[-1].strip() if len(opened) > 1 else ''
    return tail if tail.startswith('{') else ''


def _shape(loaded):
    """The call this object names. A `call` that is not one of the three is still a CALL —
    `catalog.run` answers it by naming the ones that are, and that is a result the model can
    act on, not a shape it got wrong."""
    if not isinstance(loaded, dict) or not str(loaded.get('call') or '').strip():
        return None, True
    args = loaded.get('args')
    return (str(loaded['call']).strip(), args if isinstance(args, dict) else {}), False


def advance(runtime, text, messages, state, database=None, outputs=None):
    """Did the model ask for a call? Then its reply and the call's RESULT join the
    transcript and the loop runs another round; False ends the turn.

    The reply that carried the block is never shown to the person — it is plumbing, and
    streaming it would put raw JSON in the answer, which is the exact failure a `no-tools`
    server produces when it is handed tools it cannot use. The ONE case where a block does
    reach the reader is a second malformed one: there is no round left to answer in, so the
    model's own words stand as the answer and the account says the protocol was not
    followed beside them. A blank reply plus an error frame would say less.
    """
    follow = follow_up(runtime, text, state, database, outputs)
    if follow is None:
        return False
    messages.append({'role': 'assistant', 'content': text})
    messages.append({'role': 'user', 'content': follow})
    return True
