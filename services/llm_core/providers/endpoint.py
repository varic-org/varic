"""Your server: any host the user runs that speaks the Anthropic Messages API — or, since
the second wire, the OpenAI-compatible chat-completions API.

vLLM, llama.cpp's llama-server, Ollama, LM Studio, LiteLLM. The wire is the one
`base._messages_*` already owns, so this module parses nothing of its own — it owns the
two things that actually vary between a box on someone's desk and a company GPU server:
WHERE the call goes and HOW it authenticates. That is what lets ONE credential shape
serve a local project pointing at localhost and a cloud project pointing at a shared GPU
box; only the URL's value differs.
"""

from ..catalog.model_catalog_gen import ENDPOINT_PREFIX
from . import wire_chat, wire_messages
from .base import NO_SERVER_CONNECTED, VendorRefused, _base_url, remember_server, server_facts
from .openrouter import cache_breakpoints


def _wire_model(model):
    """The name THE SERVER knows this model by — our routing prefix taken off.

    `endpoint/qwen2.5-coder:7b` is an id in OUR namespace: the prefix is what tells
    `dialect_for`/`provider_for` to route the call here at all, and it means nothing to
    the box on the other end. Sending it verbatim is a 404 from a server that is up,
    reachable and holding the model — 'model endpoint/qwen2.5-coder:7b not found' — which
    reads as a broken connection rather than a naming mistake on our side. Caught by the
    first real Ollama turn, 2026-09-14.

    IT LIVES IN THE VENDOR MODULE, beside `_wire`, because it is the same kind of fact:
    this module owns how this vendor is ADDRESSED — which host, which headers, and which
    name for the model. Stripping at the call sites instead would make every present and
    future surface remember, which is the drift the registry exists to prevent.
    """
    return model.removeprefix(ENDPOINT_PREFIX) if model else model


def _wire(api_key, base_url):
    """`(host, headers)` for this call, or the refusal a project with no server gets."""
    resolved = _base_url('endpoint', base_url)
    if not resolved:
        raise VendorRefused('endpoint', NO_SERVER_CONNECTED)
    headers = {'anthropic-version': '2023-06-01'}
    if api_key:
        # BOTH spellings, deliberately. The servers do not agree on which one they read:
        # llama.cpp and LM Studio take `Authorization: Bearer`, LiteLLM keys its virtual
        # key off the same header, vLLM takes either, and a true Anthropic-compatible
        # proxy reads `x-api-key`. A server ignores the header it does not know, so
        # sending both is the only shape that works without asking the user which
        # flavour they run — and asking is a question most of them cannot answer.
        headers['x-api-key'] = api_key
        headers['Authorization'] = f'Bearer {api_key}'
    # No key at all is a normal, supported case (`keyless` in the registry row): a
    # llama-server started without --api-key wants no auth header, and sending an empty
    # one is a 401 on some of these servers rather than the no-op it looks like.
    return resolved, headers


#: The wire spelled as `serverprobe` spells it (a route name, never a vendor). Compared
#: here, defined there; a test pins the two.
_WIRE_CHAT = 'chat-completions'


def _accepts(facts, name):
    """Whether the connect found the server takes `name` — either the bare name or llama.cpp's
    `supports_<name>` spelling from `/props`."""
    accepts = facts.get('accepts') or ()
    return name in accepts or f'supports_{name}' in accepts


#: Each wire's thinking switch, OFF. A low-effort surface (extraction, a workflow step) has
#: nothing to deliberate, and on a thinking model the thinking IS the budget (plan §8.4).
#: Messages: Anthropic's own spelling, which Ollama's Messages route honours (qwen3:8b on one
#: question: 1,007 output tokens → 4, measured 2026-10-20). Chat: the template switch vLLM,
#: llama.cpp and MLX read; Ollama's chat route answers 200 and ignores it.
_THINKING_OFF = {
    'thinking': {'thinking': {'type': 'disabled'}},
    'enable_thinking': {'chat_template_kwargs': {'enable_thinking': False}},
}


def _thinking_off(facts, effort, name):
    """`name`'s switch for this call, or None. SENT WITHOUT A CONNECT FINDING: a 200 at connect
    proves only that a server does not reject the field (Ollama's chat route takes it and
    thinks anyway), and its absence cannot tell "refused" from "never asked". A server that
    rejects it 400s once and is asked without it (`_switched`), so trying costs one round trip
    on a strict server and saves the whole budget on every other."""
    if effort not in ('none', 'low') or name in (facts.get('refuses') or ()):
        return None
    return _THINKING_OFF[name]


def _switched(url, name, extra, send):
    """`send(extra)`; on a 400 with a switch on the wire, once more without it — remembered
    for this host when that answers, so the next call does not ask again."""
    try:
        return send(extra)
    except VendorRefused as exc:
        if extra is None or exc.status != 400:
            raise
    result = send(None)
    remember_server(url, refuses=(*(server_facts(url).get('refuses') or ()), name))
    return result


#: Asked of the chat wire beside `stream`: the token counts ride the last chunk only on request.
_STREAM_USAGE = {'stream_options': {'include_usage': True}}


def _streaming(url, chat, send):
    """`send(stream, more)` — EVERY call to a user's server streams (`sse.py` says why).

    Stepped down on a 400 THAT NAMES STREAMING in the server's own words, each step once:
    without `stream_options` (a server that rejects the field), then posted whole (one that
    rejects streaming). Any other 400 is about something else — the thinking switch `_switched`
    owns, a prompt too long — and is raised as it came, so it costs no extra round trip. The
    step that answers is remembered for this host. A server that IGNORES the flag is caught in
    `sse.answer`."""
    facts = server_facts(url)
    steps = []
    if facts.get('streams') is not False:
        if chat and facts.get('stream_usage') is not False:
            steps.append((url, _STREAM_USAGE))
        steps.append((url, {}))
    steps.append((None, {}))
    dropped = {}
    for stream, more in steps:
        try:
            result = send(stream, more)
        except VendorRefused as exc:
            if exc.status != 400 or stream is None or 'stream' not in str(exc).lower():
                raise
            dropped['stream_usage' if more else 'streams'] = False
            continue
        if dropped:
            remember_server(url, **dropped)
        return result


def _with(extra, more):
    return {**(extra or {}), **more} or None


def _missing_route(exc):
    """The ONE thing that earns the other wire a try: no such route here. A 400 has the
    route and dislikes the payload; a timeout is a cold model loading; a 401 is a key."""
    return getattr(exc, 'status', None) in (404, 405)


def _cache(url, model):
    """Prompt-cache markers for this call: none, unless the "server" is the OpenRouter gateway
    and the model one it passes them through for. Every other server here is one a user runs,
    and a marker it does not know is a 400 (Groq: `property 'cache_control' is unsupported`)."""
    return cache_breakpoints('endpoint', url, _wire_model(model))


def _complete_endpoint(
    model,
    api_key,
    system,
    prompt,
    max_tokens,
    timeout,
    transport,
    json_schema=None,
    base_url=None,
    effort='',
):
    url, headers = _wire(api_key, base_url)
    facts = server_facts(url)

    reasoning = effort if effort and _accepts(facts, 'reasoning_effort') else ''

    def chat():
        return _switched(
            url,
            'enable_thinking',
            _thinking_off(facts, effort, 'enable_thinking'),
            lambda extra: _streaming(url, True, lambda stream, more: wire_chat.complete(
                'endpoint',
                url + wire_chat.CHAT_PATH,
                headers,
                _wire_model(model),
                system,
                prompt,
                max_tokens,
                timeout,
                transport,
                json_schema,
                max_tokens_key='max_tokens',  # the servers people run all take the old spelling
                reasoning_effort=reasoning,
                extra=_with(extra, more),
                stream=stream,
                cache=_cache(url, model),
            )),
        )  # fmt: skip

    if facts.get('wire') == _WIRE_CHAT:
        return chat()
    try:
        return _switched(
            url,
            'thinking',
            _thinking_off(facts, effort, 'thinking'),
            lambda extra: _streaming(url, False, lambda stream, more: wire_messages._messages_complete(
                'endpoint',
                url,
                headers,
                _wire_model(model),
                system,
                prompt,
                max_tokens,
                timeout,
                transport,
                json_schema,
                # The Messages breakpoints are Claude's: placed only where `_cache` says the
                # gateway takes the automatic one, never on a server a user runs.
                cache='auto' in _cache(url, model),
                extra=_with(extra, more),
                stream=stream,
            )),
        )  # fmt: skip
    except VendorRefused as exc:
        if not _missing_route(exc):
            raise
        # The route is absent HERE but the connect said Messages — a server that changed
        # under us. Fall through to the other wire and remember, for this process, which
        # one answered (the durable copy is the connect's; reconnecting refreshes it).
        remember_server(url, wire=_WIRE_CHAT)
        return chat()


def _round_endpoint(
    model,
    api_key,
    messages,
    tools,
    system,
    max_tokens,
    timeout,
    transport,
    base_url=None,
    effort='',
):
    url, headers = _wire(api_key, base_url)
    facts = server_facts(url)

    reasoning = effort if effort and _accepts(facts, 'reasoning_effort') else ''

    def chat():
        return _switched(
            url,
            'enable_thinking',
            _thinking_off(facts, effort, 'enable_thinking'),
            lambda extra: _streaming(url, True, lambda stream, more: wire_chat.round_(
                'endpoint',
                url + wire_chat.CHAT_PATH,
                headers,
                _wire_model(model),
                messages,
                tools,
                system,
                max_tokens,
                timeout,
                transport,
                max_tokens_key='max_tokens',
                reasoning_effort=reasoning,
                extra=_with(extra, more),
                stream=stream,
                cache=_cache(url, model),
            )),
        )  # fmt: skip

    if facts.get('wire') == _WIRE_CHAT:
        return chat()
    try:
        return _switched(
            url,
            'thinking',
            _thinking_off(facts, effort, 'thinking'),
            lambda extra: _streaming(url, False, lambda stream, more: wire_messages._messages_round(
                'endpoint',
                url,
                headers,
                _wire_model(model),
                messages,
                tools,
                system,
                max_tokens,
                timeout,
                transport,
                cache='auto' in _cache(url, model),  # as above
                extra=_with(extra, more),
                stream=stream,
            )),
        )  # fmt: skip
    except VendorRefused as exc:
        if not _missing_route(exc):
            raise
        remember_server(url, wire=_WIRE_CHAT)
        return chat()
