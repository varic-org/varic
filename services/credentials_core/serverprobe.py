"""Ask the server the user runs two questions: what do you serve, and do you speak OUR wire.

The connect half of Test server (`checks.c_connect` drives `connect` and `_serves`): the
conversation with a host varic does not own — the URL guard's dial, the byte cap, the clock,
the two routes and every sentence they can produce. Nothing here constructs a `Verdict` or a
check row; this file owns the vocabulary those are spelled in.

TWO CALLS, AND THE SECOND ONE IS THE POINT.

  GET  /v1/models    — every server in this family answers it (vLLM, llama.cpp, Ollama,
                       LM Studio, LiteLLM all serve the OpenAI-compatible
                       `{"data": [{"id": ...}]}` shape) and it costs no tokens. Validation
                       and model discovery are therefore the same request, which is why
                       nobody has to type a model id.
  POST /v1/messages  — TWICE. Once as the wire check below, and once more carrying a
                       single trivial tool, because a server can serve this route and
                       still not translate a TOOL CALL. Ollama's shim hands the model's
                       call back as ordinary text with `stop_reason: end_turn`, so a step
                       that selected tools gets `tool_calls: []` and a JSON blob in the
                       prose — it reports success having used no tool. That is a property
                       of the MODEL'S CHAT TEMPLATE, not of the server (ledger D3: two
                       models on one Ollama answer this differently), so `compat` asks it
                       PER MODEL and records the answer, and no vendor is sniffed by name.

                       THREE OUTCOMES, AND THE THIRD IS NOT THE SECOND: `tools`,
                       `no-tools`, and `unknown` for every way of not finding out — a
                       spent budget, a non-200, a body nobody recognises. `modelcaps`'
                       rule, one question over: unknown is not no. It renders no warning
                       and refuses nothing, because reading an absence as `no-tools`
                       would refuse every server connected before this existed.

                       The wire EVERY REAL CALL USES (`llm_core/providers/endpoint.py` ->
                       `base._messages_complete` / `_messages_round`). Only some of that
                       family serve it. A plain `vllm serve` does not, and the connect form
                       tells people to point this at "vLLM or LiteLLM on a server" — so
                       until this call existed such a box tested GREEN, stored, listed its
                       models in the picker, and 404'd every single turn under a sentence
                       that said "retry". `validate.py` already stated the principle it was
                       breaking, about headers rather than routes: a probe that passes
                       against something the real calls do not send has validated nothing
                       anyone will use.

WHAT COUNTS AS "DOES NOT SERVE IT" IS NARROW ON PURPOSE: 404 and 405, nothing else. A 400 is
a server that has the route and dislikes the payload — the reference Ollama answers exactly
that for an embedding model ("does not support chat") — and a timeout is a cold model being
loaded into memory, which is the commonest slow case on a laptop. Refusing on either would
tell someone their working server speaks the wrong protocol. Unknown stays selectable, the
rule `modelcaps` is built on.

IT COSTS ONE TOKEN, and that is the trade. `max_tokens: 1` against a box someone may be
paying per token for is a real if microscopic charge; a connection that tests green and
cannot run costs them the whole feature.

EVERY SENTENCE BELOW IS PUBLISHED — a check row carries the refusal to the browser and the
saved connection keeps it — and the bytes it would
otherwise quote come from a stranger's server. So: fixed sentences plus, at most, a status
code. NO RESPONSE BODY REACHES A REFUSAL. What the probe does read out of a body is the
model list, which is the whole point of the call and rides `Listing.models`.

THE TOOL QUESTION MOVED TO `compat.py` (2026-09-18), together with the rest of the
compatibility record — the served window, what the server accepts, how much a model needs —
asked per MODEL under this file's clock. What stays here is the vocabulary the answer is
spelled in (a browser test regexes `NO_TOOLS` off this file) and the connection's refusals.
"""

from typing import NamedTuple

from . import bounded, urlguard

#: The discovery call, and the one every server in this family answers.
MODELS_PATH = '/v1/models'
#: The wire the real calls try FIRST. Matches `llm_core/providers/wire_messages`.
MESSAGES_PATH = '/v1/messages'
#: The second wire — tried only when the first route is ABSENT (404/405), never on a 400
#: (the route exists and dislikes the payload) or a timeout (a cold model loading).
#: Matches `llm_core/providers/wire_chat`.
CHAT_PATH = '/v1/chat/completions'

#: Which wire this server speaks, NAMED BY ROUTE and never by vendor (the registry contract
#: forbids the vendor word in this package, and `dialect_for` already means CLI shapes).
#: Stored inside the compatibility record (`compat['wire']`) — a runtime discovery rides the
#: path Phase 1 built, with no new store field (D20). Detected, never user-overridable.
WIRE_MESSAGES = 'messages'
WIRE_CHAT = 'chat-completions'

#: Matches `llm_core/providers/endpoint.py::_wire` exactly, including sending the version
#: header to a server that may ignore it: the two must agree, because a probe that passes
#: against headers the real calls do not send has validated nothing anyone will use.
MESSAGES_VERSION = {'anthropic-version': '2023-06-01'}

#: The three answers to "can this server run a tooled turn". Spelled here because this is
#: where the question is ASKED; every reader — both stores, both planes' routes, the four
#: tooled call sites, the pane — compares against these, and `apps/frontend/test/
#: embedding_rows.test.mjs` reads this file off disk so the browser's copy cannot drift
#: from it. Only `NO_TOOLS` ever changes what anything does: the comparison is `== NO_TOOLS`
#: and never `not tools`, so both spellings of unknown (this one, and the empty string a
#: store written before the field existed holds) mean the same safe thing.
TOOLS = 'tools'
NO_TOOLS = 'no-tools'
TOOL_SUPPORT_UNKNOWN = 'unknown'

#: The tool probe's payload, and the reasons it carries no `tool_choice` (#718), live in
#: `compat.py` beside the other three questions.

#: The WHOLE conversation — discovery, the wire check and the capability pass together —
#: not per read. Per-operation timeouts alone let a slow server hold a request thread for
#: their sum, so one clock bounds the lot. A LONG ceiling, and that is a ceiling against a
#: server that never answers, not a judgement about how long a probe should take: it was
#: 25 s, sized for "a human is waiting behind the Test button", and a thinking model on
#: a laptop spent the whole of that on the probe's one short question — a working server
#: refused for being slow, which nobody asked for (2026-10-17). A cold model loading a
#: 35B checkpoint into memory is minutes, not seconds; the form says it is checking and
#: the person decides how long they will wait. TWENTY MINUTES since Test server (D1,
#: 2026-10-18): twelve required checks must all be reached for a save, and a cold 35B on a
#: laptop spends minutes on the first of them.
TOTAL_BUDGET_S = 1200

SERVER_WANTS_A_KEY = (
    'Your server asked for a key (HTTP {code}). Paste the API key it was started with and '
    'check again.'
)
SERVER_REJECTED_KEY = (
    'Your server rejected that key (HTTP {code}). Check the key it was started with and '
    'paste it again.'
)
SERVER_NOT_SERVING = (
    'Your server answered HTTP {code} at /v1/models. Check the address is the server root, '
    'with no path after it.'
)
#: The refusal that replaced the one above for the servers that never had a listing route.
#: It asks for the ONE thing actually missing, because the address in front of the user is
#: correct and "check the address" is advice they cannot act on.
NO_LISTING_NO_MODEL = (
    'Your server does not list what it serves (HTTP {code} at /v1/models), so there is '
    'nothing to choose from. Name the model you want to use and check again.'
)
#: `NOT_THE_MESSAGES_API` for the case where the id came from a PERSON rather than from the
#: server's own listing. That sentence is safe only because a listed id cannot be "no such
#: model"; with nothing listed, a 404 here is either answer, so this one names both and
#: withholds the proxy advice — telling someone whose server speaks this wire perfectly to
#: install LiteLLM because they mistyped a model name is the same wrong answer one rung down.
MESSAGES_OR_MODEL_MISSING = (
    'Your server answered HTTP {code} for that model. Check the model name, or connect a '
    'server that speaks the Messages API.'
)
NOT_A_MODEL_LIST = (
    'Your server did not answer /v1/models with a model list. Check the address points at '
    'the server itself and not at something in front of it.'
)
NO_MODELS_LISTED = (
    'Your server is reachable but lists no models. Start it with a model loaded, then check again.'
)
#: The refusal for a server that speaks NEITHER wire. It used to fire on any server without
#: `/v1/messages` — a plain `vllm serve`, the one the connect form tells people to point
#: this at — and told them to put a proxy in front of a server that now just works. Kept,
#: reworded, for the case that is still true: neither route. It is published into
#: `public_config`, so its name stays; its meaning narrowed (plan §6b).
NOT_THE_MESSAGES_API = (
    'Your server lists models but serves neither /v1/messages nor /v1/chat/completions '
    '(HTTP {code}), one of which every request uses. Put LiteLLM in front of it, or connect '
    'a server that speaks either.'
)
ANSWER_TOO_LARGE = (
    'Your server sent more than this can read at /v1/models. Check the address points at '
    'the model server itself and not at something in front of it.'
)
TOOK_TOO_LONG = (
    'Your server did not finish answering within {seconds} seconds. Check it is running and '
    'not overloaded, then check again.'
)


#: Which of the four connection checks a `Listing` refusal belongs to (`checks.c_connect`).
REACHABLE, KEY, MODEL, WIRE = 'reachable', 'key_accepted', 'model_available', 'wire'


class Listing(NamedTuple):
    """The listing half of the connect conversation: the guard has passed, `/v1/models` was
    asked. `error` is a refusal sentence and `stage` which question it answers."""

    error: str
    stage: str = ''
    models: tuple = ()
    listed: bool = False
    body: bytes = b''
    status: int | None = None
    needs_model: bool = False


def connect(secret, base_url, headers, until, *, model=''):
    """`GET /v1/models` and what it means — the first half of the connect conversation."""
    answered = _get(MODELS_PATH, base_url, headers, until)
    if secret and not isinstance(answered, str) and answered[0] in (401, 403):
        # Some servers refuse a request that carries the key twice. Asked once more the way
        # OpenAI-compatible clients spell it before the key is blamed.
        answered = _get(MODELS_PATH, base_url, key_headers(secret, WIRE_CHAT), until)
    if isinstance(answered, str):
        return Listing(answered, stage=REACHABLE)
    status, body = answered
    if status in (401, 403):
        # The only thing that can tell a user whether their server wants a key is their
        # server. Which sentence they get turns on whether they gave one, because the two
        # have different fixes — start here, or check what you pasted.
        #
        # BEFORE THE ROUTE-ABSENT BRANCH BELOW, AND THAT ORDER IS THE POINT. A 401 is a route
        # that EXISTS and would not answer us; reading it as "no listing here" would connect a
        # server on a key it had already rejected. Proven on one host: `/anthropic/v1/models`
        # 404s there while `/v1/models` 401s, and only the first means the route is absent.
        return Listing(_key_sentence(secret, status), stage=KEY)
    # NARROW ON PURPOSE, the same rule this module already applies one route over: 404 and
    # 405 are "there is no such route here", and nothing else is. A 500 is a listing route
    # having a bad day and a 200 that is not a list is something in front of the server —
    # both still earn their own sentences below.
    listed = status not in (404, 405)
    if listed and status != 200:
        return Listing(SERVER_NOT_SERVING.format(code=status), stage=MODEL)
    models = _model_ids(body) if listed else ()
    if listed:
        if models is None:
            return Listing(NOT_A_MODEL_LIST, stage=MODEL)
        if not models:
            return Listing(NO_MODELS_LISTED, stage=MODEL)
    elif model.strip():
        # What the user typed IS the list. There is no other source, and one name is enough
        # to ask the two questions everything below this line is made of.
        models = (model.strip(),)
    else:
        return Listing(NO_LISTING_NO_MODEL.format(code=status), stage=MODEL, needs_model=True)
    return Listing('', models=models, listed=listed, body=body, status=status)


def key_headers(secret, wire):
    """The headers a call on `wire` carries: the key in the ONE header that wire's own clients
    send (the same one pi sends, which check 12 proves). A server may refuse a request that
    names the key twice, so once the wire is known it is never sent twice."""
    if wire == WIRE_CHAT:
        return {'Authorization': f'Bearer {secret}'} if secret else {}
    return {**MESSAGES_VERSION, **({'x-api-key': secret} if secret else {})}


def _headers(secret):
    headers = dict(MESSAGES_VERSION)
    if secret:
        # BOTH spellings, only while the wire is unknown: servers do not agree on which one
        # they read, and most ignore the other. `connect` and `_serves` ask again with one
        # when a server refuses the pair.
        headers['x-api-key'] = secret
        headers['Authorization'] = f'Bearer {secret}'
    return headers


def _key_sentence(secret, status):
    return (SERVER_REJECTED_KEY if secret else SERVER_WANTS_A_KEY).format(code=status)


def _serves(base_url, headers, model, secret, until, *, listed=True, seen=None):
    """`(refusal, wire)` — the sentence refusing a server that speaks neither wire, or the
    wire it does speak. Messages knocks first; the chat route is tried ONLY when the first
    route is absent (404/405) — a 400 has the route and dislikes the payload, a timeout is a
    cold model loading, and neither says anything about which wire the box speaks.

    Asks with the FIRST id the server itself listed, so a 404 cannot be "no such model" on
    any server whose two routes agree about what it holds. `max_tokens: 1` keeps it the
    smallest real call there is.

    `listed` IS WHAT MAKES THAT SENTENCE SAFE, so when it is False both the sentence AND the
    statuses that earn it change.

    A server with no listing route was asked about an id a PERSON typed, so a 404 is either
    answer — no such route, or no such model — and naming the protocol would tell someone
    whose vendor endpoint speaks this wire perfectly to put a proxy in front of it because
    they mistyped a model name.

    AND EVERY OTHER 4xx BECOMES A REFUSAL THERE, WHERE A LISTED ID PASSES ON A 400. Found by
    running it: a live LiteLLM answers 400, not 404, for an id it does not serve. For a listed
    id a 400 really is the route disliking the payload — the reference Ollama says exactly
    that about an embedding model — and the list has other entries. With nothing listed the
    model name is the only thing in that request anybody chose, and the list IS that one name,
    so passing stored a connection that tests green and fails every turn. A 5xx and a timeout
    still pass: a busy box is not evidence about a model id.

    EVERY AMBIGUOUS ANSWER PASSES. A transport failure, a spent budget or a body too large
    all leave the question unanswered, and this is the one check that can refuse a server
    which has already proven it is reachable and holding models — so it refuses only on the
    two statuses that mean "no such route here".
    """
    import httpx

    from .checks import wireshape  # lazy: the `checks` package imports this module

    payload = {'model': model, 'max_tokens': 1, 'messages': [{'role': 'user', 'content': 'hi'}]}
    wire = WIRE_MESSAGES
    # A 200 on the Messages route that is not a message: a gateway may answer 200 for a route
    # it does not have. The chat route is asked before that is believed; this is the answer
    # when chat is no better.
    doubted = None
    for wire, path in ((WIRE_MESSAGES, MESSAGES_PATH), (WIRE_CHAT, CHAT_PATH)):
        url = urlguard.probe_url(base_url, path)
        try:
            status, body = bounded.post(url, headers, payload, until)
            if secret and status in (401, 403):
                status, body = bounded.post(url, key_headers(secret, wire), payload, until)
        except (bounded.TooLarge, bounded.OutOfTime, httpx.HTTPError, httpx.InvalidURL):
            return None, WIRE_MESSAGES if doubted else wire
        parsed = bounded.loads(body)
        replied = status == 200 and wireshape.parse(parsed, wire == WIRE_CHAT) is not None
        if doubted and (status in (404, 405) or (status == 200 and not replied)):
            if seen is not None:
                seen.update(doubted)
            return None, WIRE_MESSAGES
        if status in (401, 403):
            # A server that guards only the expensive route. Same two fixes as above, and
            # BEFORE the width below: a key problem has its own remedy and must not be
            # reported as a model name someone should re-type.
            return _key_sentence(secret, status), wire
        if seen is not None:
            # For Test server (G8): whether the answer that passed was JSON at all.
            seen.update(status=status, json=isinstance(parsed, dict))
        if wire == WIRE_MESSAGES and status == 200 and not replied:
            doubted = {'status': status, 'json': isinstance(parsed, dict)}
            continue
        if status in (404, 405):
            continue  # no such route HERE — the one case that earns the other wire a try
        if not listed and 400 <= status < 500:
            return MESSAGES_OR_MODEL_MISSING.format(code=status), wire
        return None, wire
    if listed:
        return NOT_THE_MESSAGES_API.format(code=status), wire
    return MESSAGES_OR_MODEL_MISSING.format(code=status), wire


def _get(path, base_url, headers, until):
    """`(status, body)` or the SENTENCE refusing this attempt — never an exception.

    `InvalidURL` IS NOT AN `HTTPError` — its mro is (InvalidURL, Exception), so catching the
    latter alone let three ordinary pastes escape as tracebacks instead of verdicts: a URL
    with a tab or a line break in it (urlparse strips those, httpx does not), and an octal
    IPv4 literal. This function's entire contract is that it returns a sentence, so the
    widest exception a reachability probe can produce has to land inside it.
    """
    import httpx

    try:
        return bounded.get(urlguard.probe_url(base_url, path), headers, until)
    except bounded.TooLarge:
        return ANSWER_TOO_LARGE
    except bounded.OutOfTime:
        return TOOK_TOO_LONG.format(seconds=TOTAL_BUDGET_S)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        # The CLASS, never the message: httpx quotes the offending request — the key with
        # it — and this sentence is published.
        return urlguard.UNREACHABLE.format(name=type(exc).__name__)


def _model_ids(body):
    """The ids in an OpenAI-compatible model list, or None when the body is not one.

    None and `()` are different answers with different remedies — "that is not a model
    server" against "start it with a model loaded" — and collapsing them would send a user
    with an empty vLLM off to re-check a URL that is perfectly correct.

    Every entry is checked rather than trusted: this body is written by whatever the user
    pointed at, so a dict where a list was expected is an ordinary Tuesday, not an exception.
    """
    parsed = bounded.loads(body)
    data = parsed.get('data') if isinstance(parsed, dict) else None
    if not isinstance(data, list):
        return None
    return _fold_aliases(
        m['id'] for m in data if isinstance(m, dict) and isinstance(m.get('id'), str) and m['id']
    )


def _fold_aliases(ids) -> tuple:
    """One id per set of weights, in the server's order.

    MLX's server lists what it loaded TWICE: under the hub id it was asked for
    (`mlx-community/Qwen3.6-35B-A3B-6bit`) and under the folder it read the weights from
    (`/Users/me/.local-ai/models/mlx-community--Qwen3.6-35B-A3B-6bit` — the hub cache
    spelling, `/` written `--`). The second is WHERE the first is on that machine's disk,
    not a second model, and shown as one it put a path from someone else's filesystem in
    the Models tab and the chat picker as if it were a choice. A path whose last segment is
    a listed hub id's cache spelling is folded into that id; any other path is kept, because
    a server really can serve a model that has no hub name.
    """
    listed = tuple(ids)
    cached = {i.replace('/', '--') for i in listed if not i.startswith('/')}
    # The LAST segment of the path, read with `rsplit` and nothing else: this file is under
    # the one-normaliser gate (`test_urlguard.OneNormaliserOrNone`), and a trailing-slash
    # trim here, even of a model id, is what that gate exists to refuse.
    return tuple(i for i in listed if not (i.startswith('/') and i.rsplit('/', 1)[-1] in cached))
