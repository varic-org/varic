"""Checks 1–4: the connection — today's gate, with today's sentences.

One conversation answers all four (`serverprobe.connect` + `serverprobe._serves`), so the
first check asks it and files each answer under the check it belongs to; the other three
read their result back. A refusal keeps the exact sentence `serverprobe` writes, which is
what keeps `Verdict.error` byte-identical for the legacy projection.
"""

from .. import bounded, modelcaps, serverprobe
from . import redact
from .catalog import check
from .result import FAILED, NOT_A_REPLY, PASSED, REQUIRED, Result

#: The given model is not one the server lists.
NOT_LISTED = (
    'Your server does not list {model}. Pick one of the models it lists, or check the name.'
)

_ORDER = (serverprobe.REACHABLE, serverprobe.KEY, serverprobe.MODEL, serverprobe.WIRE)
_EXPLAIN = {
    serverprobe.REACHABLE: 'Varic could reach the address you gave, and it is an address this '
    'plane is allowed to call.',
    serverprobe.KEY: 'Your server accepted the key (or needs none).',
    serverprobe.MODEL: 'The model you picked is one your server is serving.',
    serverprobe.WIRE: 'Your server speaks {wire}, which Varic uses for every request.',
}
_WIRE_NAMES = {
    serverprobe.WIRE_MESSAGES: 'the Messages API',
    serverprobe.WIRE_CHAT: 'Chat Completions',
}


def wire_name(wire):
    return _WIRE_NAMES.get(wire, 'a supported API')


def _stage_of(sentence):
    """Which check a `_serves` refusal answers: its key sentences, a model the server would
    not answer for, or neither wire."""
    if sentence.startswith(('Your server asked for a key', 'Your server rejected that key')):
        return serverprobe.KEY
    if sentence.startswith('Your server answered HTTP') and 'for that model' in sentence:
        return serverprobe.MODEL
    return serverprobe.WIRE


def _conversation(ctx):
    """`{check id: Result}` for the four connection checks, filling `ctx` as it learns."""
    out = {}

    def fail(stage, sentence, requests=()):
        out[stage] = Result(stage, FAILED, sentence, requests=list(requests))
        return out

    def ok(stage, requests=()):
        out[stage] = Result(stage, PASSED, requests=list(requests))

    if ctx.refusal:
        return fail(serverprobe.REACHABLE, ctx.refusal)
    # Every connect-stage request runs watched (G2): Stop ends one waiting on a silent server.
    found = ctx.watched(
        lambda: serverprobe.connect(
            ctx.secret, ctx.base_url, ctx.headers, ctx.until, model=ctx.requested_model
        )
    )
    listing = {
        'label': '',
        'sent': f'GET {serverprobe.MODELS_PATH}',
        'got': _listing_got(found, ctx.secret),
        'status': found.status,
        'ms': None,
        'first_ms': None,
    }
    ctx.needs_model = found.needs_model
    if found.error:
        for stage in _ORDER[: _ORDER.index(found.stage)]:
            ok(stage)
        return fail(found.stage, found.error, [listing])
    ok(serverprobe.REACHABLE, [listing])
    ok(serverprobe.KEY)
    ctx.models, ctx.listed = found.models, found.listed
    ctx.listing = bounded.loads(found.body) if found.listed else None
    ctx.embedders = ctx.watched(
        lambda: modelcaps.embedding_models(ctx.base_url, ctx.headers, ctx.models, ctx.until)
    )
    chatty = [m for m in ctx.models if m not in ctx.embedders] or list(ctx.models)
    if ctx.requested_model and ctx.listed and ctx.requested_model not in ctx.models:
        return fail(serverprobe.MODEL, NOT_LISTED.format(model=ctx.requested_model))
    ctx.model = ctx.requested_model or chatty[0]
    # Its own deadline (the first inference's 5 minutes), never the whole run's clock.
    until = ctx.slice_until()
    seen = {}
    sentence, wire = ctx.watched(
        lambda: serverprobe._serves(
            ctx.base_url, ctx.headers, ctx.model, ctx.secret, until, listed=ctx.listed, seen=seen
        )
    )
    asked = {
        'label': '',
        'sent': f'POST {serverprobe.MESSAGES_PATH} (one-token message), then '
        f'{serverprobe.CHAT_PATH} only if that route is absent or does not answer with a message',
        'got': sentence or f'Answered on {wire_name(wire)}.',
        'status': None,
        'ms': None,
        'first_ms': None,
    }
    if sentence:
        stage = _stage_of(sentence)
        for s in _ORDER[1 : _ORDER.index(stage)]:
            ok(s)
        return fail(stage, sentence, [asked])
    if seen.get('status') == 200 and not seen.get('json'):
        # An HTML page (or anything not JSON) on the model route is not an API (G8).
        ok(serverprobe.MODEL)
        return fail(serverprobe.WIRE, NOT_A_REPLY, [asked])
    ctx.wire = wire
    ctx.headers = serverprobe.key_headers(ctx.secret, wire)
    ok(serverprobe.MODEL)
    ok(serverprobe.WIRE, [asked])
    return out


def _listing_got(found, secret):
    if found.status is None:
        return found.error
    if found.models and found.listed:
        return f'HTTP {found.status}\n' + redact.excerpt(list(found.models), [secret])
    return f'HTTP {found.status}'


def _reachable(ctx):
    ctx.connection = _conversation(ctx)
    return ctx.connection[serverprobe.REACHABLE]


def _filed(stage):
    return lambda ctx: ctx.connection[stage]


check(
    serverprobe.REACHABLE,
    1,
    REQUIRED,
    'Server reachable',
    requires=(),
    features='CAWKX',
    explain=_EXPLAIN[serverprobe.REACHABLE],
)(_reachable)
for _n, _stage, _title in (
    (2, serverprobe.KEY, 'Key accepted'),
    (3, serverprobe.MODEL, 'Model available'),
    (4, serverprobe.WIRE, 'Speaks a supported API'),
):
    check(
        _stage,
        _n,
        REQUIRED,
        _title,
        requires=(_ORDER[_n - 2],),
        features='CAWKX',
        explain=_EXPLAIN[_stage],
        about='Checks your server speaks the Messages API or Chat Completions, which Varic uses '
        'for every request.'
        if _stage == serverprobe.WIRE
        else '',
    )(_filed(_stage))
