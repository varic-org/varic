"""The vocabulary every vendor speaks, and the wire helpers they share.

A provider module implements two functions against this file and registers them in
`registry.py`; nothing else in the package may know its name (split out of
vendor_complete.py 2026-09-06 so "add a vendor" is a folder-and-a-row change).
"""

import os

from ..budget import exhausted, is_overflow


class CompletionResult:
    """What every vendor's answer is reduced to — the shape the surfaces consume."""

    def __init__(
        self,
        text,
        model,
        input_tokens=0,
        output_tokens=0,
        stop_reason='',
        cache_read=None,
        cache_write=None,
        cost=None,
    ):
        self.text = text
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.stop_reason = stop_reason
        # Prompt-cache counts, DISJOINT from `input_tokens` (which is the uncached
        # remainder once a prefix caches). None on a wire that reports no such count —
        # never a confident zero; a consumer sums them into its own shape.
        self.cache_read = cache_read
        self.cache_write = cache_write
        # USD the vendor reported it billed; None when not reported.
        self.cost = cost


class VendorRefused(Exception):
    """A named, actionable refusal — never a bare traceback (R6: something to press).

    `provider` is machine-readable; str(exc) is the sentence a user could act on.
    """

    def __init__(self, provider, message, status=None):
        self.provider = provider
        #: The HTTP status behind an HTTP refusal, else None. Read by `endpoint.py` to tell
        #: "no such route" (404/405 → try the other wire) from every other answer.
        self.status = status
        super().__init__(message)


class Blip(VendorRefused):
    """A failure in transit a resend may get past: the answer broke off or ended early, the
    connection dropped after the request went out, the far end was overloaded for a moment.
    `retries` is how many resends it earns (`resend.py`)."""

    def __init__(self, provider, message, status=None, retries=2):
        super().__init__(provider, message, status)
        self.retries = retries


_BASE_URLS = {
    'anthropic': ('VARIC_ANTHROPIC_BASE_URL', 'https://api.anthropic.com'),
    'openai': ('VARIC_OPENAI_BASE_URL', 'https://api.openai.com'),
    'google': ('VARIC_GOOGLE_BASE_URL', 'https://generativelanguage.googleapis.com'),
    # The one vendor with NO default, and that is the point: `endpoint` IS whichever
    # server the project pointed at, so an empty URL means "no server connected" — a
    # refusal with something to press — not a broken vendor quietly posting somewhere.
    'endpoint': ('VARIC_ENDPOINT_BASE_URL', ''),
    # The root: `_base_url` drops a trailing `/v1` and the wire adds its own.
    'openrouter': ('VARIC_OPENROUTER_BASE_URL', 'https://openrouter.ai/api'),
}

#: The other half of that empty default: the sentence a project with no server connected
#: gets. It lives here, beside the table it answers for, because two callers need the same
#: words — the vendor's own `_wire`, which is the last line of defence, and `target.resolve`,
#: which refuses BEFORE the env fallback can turn a missing connection into a quiet call to
#: whatever `VARIC_ENDPOINT_BASE_URL` happens to name on this host.
NO_SERVER_CONNECTED = (
    'This project has no server connected — connect your server on the Models page and retry.'
)


#: The OTHER limit a server the user runs can have, and the one that used to be silent.
#: A box can serve this whole wire and still not translate a TOOL CALL: Ollama's shim hands
#: the model's call back as ordinary text, so a turn that offered tools gets `tool_calls: []`
#: and a JSON blob in the prose — it completes, reads nothing, and reports success. The
#: connect probe asks (`credentials_core.serverprobe`) and `target.resolve` refuses here
#: rather than letting that turn run.
#:
#: IT LEADS WITH WHAT THIS MEANS FOR THE READER and names no protocol. "No `tool_use` content
#: block" is true and useless; what they need is that the work will not actually happen, and
#: that LiteLLM in front of the same model fixes it — the remedy the neighbouring refusal
#: (`serverprobe.NOT_THE_MESSAGES_API`) already names, and genuinely the fix here too.
#:
#: IT HAS TO FIT THROUGH `runtime/scrub.sanitize_error`, and the first draft did not.
#: Chat's error frame routes every exception through that default-redact sanitizer, which
#: collapses anything over 200 characters — or containing a word from its leaky list — into
#: 'AI service error (VendorRefused)'. The 232-character first version came out of a real
#: chat turn as exactly that shrug, which is the mute failure R256 forbids and which no
#: amount of care in this string would have fixed. So: under 200 characters, no leaky word,
#: and the two facts that matter survive intact.
SERVER_CANNOT_USE_TOOLS = (
    'This needs the model to look things up as it works, and this project’s server can’t — '
    'it answers in words instead, so nothing gets read. Put LiteLLM in front of it, or use '
    'a server that can.'
)


#: WHAT THE CONNECT LEARNED ABOUT A SERVER, keyed by its resolved host: which wire it speaks
#: and which thinking switches it accepts (`compat`). `target.resolve` writes it on every
#: call — every surface resolves right before it dials — and `endpoint.py` reads it at the
#: wire. Per process, never persisted; the store is the durable copy. This is the seam that
#: lets a runtime fact reach the vendor module without threading two more arguments through
#: six surfaces and eight registry signatures (D22's constraint, worked around one more time).
_SERVER_FACTS = {}


def remember_server(base_url, **facts):
    if base_url:
        _SERVER_FACTS[base_url] = {**_SERVER_FACTS.get(base_url, {}), **facts}


def server_facts(base_url):
    return dict(_SERVER_FACTS.get(base_url or '', {}))


#: Varic's own model proxy, per vendor: the desktop's team pass (`devtools.team_link`) or a
#: box's job token (`runner`) names it. The one per-call address a fixed-address vendor may be
#: pointed at; every other override is refused (`vendor_complete`), because nothing vets it on
#: the way out.
_RELAYS = {}

#: A token good only at that proxy: a member's team pass, a box job's token.
PASS_PREFIXES = ('vmp_', 'vjt_')


def allow_relays(urls):
    """Replace the relay addresses with `urls`, {vendor: proxy root} (none when no pass)."""
    from credentials_core.urlguard import canonical

    _RELAYS.clear()
    _RELAYS.update({v: canonical(u) for v, u in urls.items() if u})


def add_relay(vendor, url):
    """One more relay beside those held: a box's job-token address for one vendor."""
    allow_relays({**_RELAYS, vendor: url})


def is_relay(url):
    from credentials_core.urlguard import canonical

    return bool(url) and canonical(url) in _RELAYS.values()


def is_pass(key):
    return str(key or '').startswith(PASS_PREFIXES)


def pass_route(provider, api_key, base_url):
    """The address this call dials. FAIL-CLOSED for a Varic pass: it is sent to its vendor's
    proxy, never anywhere else — a pass at a vendor's own address is a live bearer token
    handed to a third party. Any other key keeps the caller's `base_url`."""
    if not is_pass(api_key):
        return base_url
    proxy = base_url if is_relay(base_url) else None if base_url else _RELAYS.get(provider)
    if proxy:
        return proxy
    raise VendorRefused(
        provider,
        f"This call carries a Varic pass, which works only through Varic's model proxy, and no "
        f'proxy address for {_who(provider)} is known here — sign in to the workspace again.',
    )


def _base_url(provider, override=None):
    """The host this call goes to: the caller's override, else the env var, else the default.

    The override is a PARAMETER rather than an endpoint-only quirk because a per-project
    base URL is the same mechanism either way — a project pointing `endpoint` at a
    llama-server on localhost, and an enterprise pointing `anthropic` at its own
    LiteLLM/Bedrock gateway. Threading it through the one
    resolver keeps that a capability every vendor has instead of a second code path.

    THE NORMALISATION IS NOT LOCAL, and that is the fix. This value can be TYPED: the
    endpoint host is pasted by a user, validated by a probe, stored, and then read back
    here. Three places did that normalising with three different rules — the save stored the
    raw string, this did `.strip().rstrip('/')`, the probe rebuilt from the parse — so an
    address with a fragment in it tested green and then posted to a path httpx dials as `/`.
    `urlguard.canonical` is now the single rule all three share; see its docstring.

    The import is lazy for the reason httpx's is: nothing about a vendor call should make
    `import llm_core` drag in the credential package on a host that never resolves one.
    """
    from credentials_core.urlguard import canonical

    env, default = _BASE_URLS[provider]
    return canonical(override or os.environ.get(env, default))


def _post(url, headers, payload, timeout, transport):
    import httpx  # lazy: llm_core imports clean on hosts that never complete over HTTP

    with httpx.Client(transport=transport, timeout=timeout) as client:
        return client.post(url, headers=headers, json=payload)


def _reached(provider, url, headers, payload, timeout, transport):
    """`_post`, with a transport failure turned into a NAMED refusal.

    THE COMMONEST FAILURE OF A SELF-HOSTED BOX had no sentence: the server is not running,
    the port is wrong, the name does not resolve — and a raw `httpx.ConnectError` came out
    of the vendor call as a bare traceback, which is the one thing `VendorRefused` exists to
    prevent (R6: something to press). Every other vendor here answers from an address we
    publish; `endpoint` answers from one a person typed this morning, so this is its normal
    Monday rather than an exotic case.

    `InvalidURL` IS NOT AN `httpx.HTTPError` — its mro is (InvalidURL, Exception) — and
    catching only the latter is exactly the hole that let an octal IPv4 literal escape as a
    traceback from the probe on this same branch.

    The CLASS names the failure, never the message: httpx reports several of these by
    quoting the request, and the request carries the key. Same discipline as
    `credentials_core/validate._unreachable`, whose sentence this matches.
    """
    import httpx

    try:
        return _post(url, headers, payload, timeout, transport)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise unreachable(provider, exc) from exc


#: How a sentence NAMES the far end: the product's name for it, never our id. `endpoint` is
#: not a vendor — it is whichever server the project pointed at — and "Could not reach
#: endpoint" is not a sentence anyone can act on. The ONE table: every refusal that names a
#: vendor, here or in a caller, reads it through `_who`.
_WHO = {
    'anthropic': 'Anthropic',
    'openai': 'OpenAI',
    'google': 'Google',
    'endpoint': 'your server',
    'openrouter': 'OpenRouter',
}

#: Where a rejected key is replaced, for the far ends whose key is not on Integrations.
_KEY_FIX = {'endpoint': 'check the key for it on this project’s Models page and retry.'}

UNREACHABLE = 'Could not reach {who} ({name}). Check it is running and reachable from here.'


def _who(provider):
    return _WHO.get(provider, provider)


#: A 400 on a schema-forced call is the SERVER rejecting `tool_choice` — say so (D6).
FORCED_SHAPE_REFUSED = (
    '{who} answered 400 to the forced output shape (tool_choice) — the server rejected it, '
    'not the model: {detail}'
)


def _envelope(resp):
    """The vendor's JSON error object, {} for anything else — a proxy's HTML page is not a
    sentence anybody wrote for the reader, and it stays out (see `ANSWERED`)."""
    try:
        body = resp.json()
    except ValueError:
        return {}
    if not isinstance(body, dict):
        return {}
    error = body.get('error')
    if isinstance(error, dict):
        return error
    return {'message': error if isinstance(error, str) else body.get('message') or ''}


def _refuse_http(provider, resp, forced_shape=False):
    """A non-200 as a NAMED refusal (`refusal_sentence`). `overflow` says the server found
    the request bigger than the model's window — read off its whole error, whose code the
    sentence does not carry."""
    code = resp.status_code
    error = _envelope(resp)
    kind, said = refusal_sentence(provider, code, error, resp)
    if not kind and code == 400 and forced_shape:
        said = FORCED_SHAPE_REFUSED.format(who=_who(provider), detail=resp.text[:60].strip())
    refused = (Blip if transient(code, kind) else VendorRefused)(provider, said, status=code)
    refused.overflow = is_overflow(VendorRefused(provider, str(error)))
    return refused


#: The non-2xx nobody above has a specific sentence for: the status code and a fixed
#: sentence. The RAW BODY never rides it — a proxy in front of a user's server answers 502
#: with a whole HTML page. What `_refuse_http` appends is only the `message` of a JSON error
#: envelope, redacted and capped (`_words`): the vendor's own sentence, which is the one
#: fact a person can act on when the class alone ("denied", "no quota") does not say why.
ANSWERED = '{who} answered {code} — retry, and check that server’s own log for the reason.'
#: The same, of a hosted vendor: there is no log of it the user can read, and a 4xx is its
#: answer to THIS request (a model id it does not know) -- sent again, it answers the same.
ANSWERED_HOSTED = '{who} answered {code} — retry in a moment.'
REFUSED_REQUEST = '{who} refused this request ({code}).'


SPENT_THINKING = (  # measured (D2): qwen3:8b at 4096 thinks the whole budget, writes nothing
    '{who} spent its whole output budget ({n}) thinking and wrote no answer — turn its '
    'thinking down or raise its context limit on the server, or ask a shorter question.'
)


class SpentThinking(VendorRefused):
    """`SPENT_THINKING`, as its own class: the one refusal a larger budget can answer."""


#: A 200 that is not JSON, on ANY wire — a proxy's HTML page, a half-written stream (D4).
NOT_JSON = (
    '{who} answered 200 with something that is not JSON ({detail}) — check the base URL '
    'points at the API, not a web page.'
)


def _json_body(provider, resp):
    """The body, or a named refusal instead of a `JSONDecodeError` out of the module (D4)."""
    try:
        return resp.json()
    except ValueError as exc:
        detail = (resp.text[:36].strip() or 'empty body').replace('\n', ' ')
        raise VendorRefused(provider, NOT_JSON.format(who=_who(provider), detail=detail)) from exc


def spent_thinking(provider, stop_reason, text, calls, max_tokens):
    """A spent budget + no text + no call is not an answer (D2). Raised from the two FACADES
    so every vendor's spelling of "ran out" is caught; a retry at the same budget is the same."""
    if exhausted(stop_reason) and not (text or '').strip() and not calls:
        raise SpentThinking(provider, SPENT_THINKING.format(who=_who(provider), n=max_tokens))


#: The refusals a PERSON CAN ACT ON, keyed by the vendor's own `error.type`. Keyed by type
#: rather than by status because the type is the vendor's classification and does not move
#: when a status is reused; the status table below is the fallback for a non-JSON body,
#: which leaves `.type` None. Wording follows `harnesses/claude/auth.py`: name the vendor,
#: name the action, stay under ~200 chars, and never echo anything key-shaped — these
#: sentences are posted verbatim into a customer's Slack thread.
_SDK_REFUSALS = {
    'billing_error': (
        '{p} would not run this step: the account is out of API credit. Top up the {p} '
        'account (or connect a different key for this project), then retry.'
    ),
    'authentication_error': (
        '{p} rejected this credential — reconnect the {p} key for this project and retry.'
    ),
    # Same rejection, but we know WHICH credential was spent. `{s}` is a phrase naming it
    # ("the key this project has connected", "the platform key this deployment falls back
    # to"), because the generic sentence above sends a person to reconnect a project key
    # that, on the fallback rung, does not exist — advice that cannot be followed.
    'authentication_error_sourced': ('{p} rejected {s}. Reconnect it for this project and retry.'),
    'permission_error': (
        '{p} refused this credential — it is not allowed to use this model. Check the '
        "key's permissions for this project, then retry."
    ),
    'rate_limit_error': '{p} is rate-limiting this key — retry shortly.',
    'spend_cap': (
        'This run reached Varic’s spend limit, so it stopped. Nothing is wrong with your key.'
    ),
}

#: `.type` is absent when the body is not the vendor's JSON envelope (a proxy's HTML 502,
#: a truncated response). These four statuses mean the same four things above.
_SDK_STATUS = {402: 'billing_error', 401: 'authentication_error', 403: 'permission_error'}

#: Credit exhaustion does not always arrive as 402. Anthropic has long returned it as a
#: 400 `invalid_request_error` whose message names the credit balance, and a run that
#: died that way must not read as a generic bad request. This is the ONLY phrase match in
#: here, and it is deliberately narrow: a 400 is also what a down MCP source produces
#: (the vendor rejects the WHOLE request when any declared server is unreachable, without
#: saying which), and mislabelling that as "out of credit" sends someone to top up an
#: account that is fine. Unrecognised 400s therefore stay unnamed on purpose.
_OUT_OF_CREDIT = 'credit balance'


def refusal_kind(error_type=None, status=None, text=''):
    """Which of `_SDK_REFUSALS` a refusal is, from its parts, or None when it cannot be named.

    `refuse_sdk`'s classification, shared with the Claude CLI harness, which sees the same
    refusal with no SDK exception: an error type, maybe a status, and the vendor's sentence.
    `text` is matched for the credit balance and Varic's spend-cap code (`SPEND_CAP`)."""
    if spend_capped(error_type, text):
        return 'spend_cap'
    kind = error_type if error_type in _SDK_REFUSALS else _SDK_STATUS.get(status)
    if kind is None and status == 429:
        kind = 'rate_limit_error'
    if kind is None and _OUT_OF_CREDIT in (text or '').lower():
        kind = 'billing_error'
    return kind


def refuse_sdk(provider, exc, source=None):
    """A vendor SDK exception as a NAMED `VendorRefused`, or None when it cannot be named.

    `source` NAMES THE CREDENTIAL THAT WAS ACTUALLY SPENT, and only an auth rejection uses
    it. Anthropic's own sentence for a dead key is "API key is invalid." — true, useless,
    and identical whether the key came from this project's own connection or from the
    deployment-wide fallback. A person reading it cannot tell which one to go and fix, and
    on 2026-09-24 that cost an afternoon: the project had no credential at all, the platform
    key behind it had been revoked, and the chat card said only that a key was invalid.
    Callers that can say where the key came from pass it; callers that cannot pass nothing
    and get the generic sentence, unchanged.

    NONE IS THE IMPORTANT HALF, and the reason this returns rather than raises. A named
    refusal fails its node loudly with a sentence a person can act on; everything else
    must keep whatever degrade the caller already had. Guessing in the confident
    direction is the worse error — "you are out of API credit" sent to someone whose
    real problem was a dropped MCP source costs them the actual diagnosis, and they have
    no way to tell it is wrong.

    So only four things are named: the vendor's own `billing_error`, `authentication_error`,
    `permission_error` and `rate_limit_error`, plus the one 400 that spells out a credit
    balance. A 500, a 529, a timeout, a connection drop and every unrecognised 400 come
    back None — transient or unclassified, and both belong in the degrade path.
    """
    try:
        import anthropic  # lazy: llm_core imports clean on hosts with no vendor SDK
    except ImportError:
        return None
    if not isinstance(exc, anthropic.APIStatusError):
        return None
    text = _sdk_text(exc) if exc.status_code == 400 else ''
    kind = refusal_kind(exc.type, exc.status_code, text)
    if kind is None:
        return None
    if kind == 'authentication_error' and source:
        return VendorRefused(
            provider,
            _SDK_REFUSALS['authentication_error_sourced'].format(p=_who(provider), s=source),
        )
    return VendorRefused(provider, _SDK_REFUSALS[kind].format(p=_who(provider)))


def _sdk_text(exc):
    """The vendor's own sentence off an SDK error — the JSON envelope's message where
    there is one, else whatever the SDK put in `.message`. Read only to recognise the
    credit-balance 400; never posted, so a non-dict body is a miss rather than a raise."""
    body = getattr(exc, 'body', None)
    if isinstance(body, dict):
        error = body.get('error')
        if isinstance(error, dict) and error.get('message'):
            return str(error['message'])
        if body.get('message'):
            return str(body['message'])
    return str(getattr(exc, 'message', '') or '')


class RoundResult:
    """One round's answer: text so far, tool calls (empty = final), and bookkeeping."""

    def __init__(
        self,
        text,
        tool_calls,
        stop_reason,
        model,
        input_tokens=0,
        output_tokens=0,
        withdrawn=(),
        cache_read=None,
        cache_write=None,
        cost=None,
    ):
        self.text = text
        self.tool_calls = tool_calls  # [{'id': str, 'name': str, 'input': dict}]
        self.stop_reason = stop_reason  # 'tool_use' | 'end_turn' | vendor's own word
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        # Same contract as CompletionResult: disjoint from `input_tokens`, None when the
        # wire reports no such count.
        self.cache_read = cache_read
        self.cache_write = cache_write
        self.cost = cost  # same contract as CompletionResult
        # [(tool name, reason)] the vendor REFUSED this round and the round retried without
        # — a per-tool schema rejection, never a whole-step failure. The loop takes each
        # out of the next offer and reports it once.
        self.withdrawn = list(withdrawn)


# The refusal's class and sentence live in `refusal.py` (this file is at the size ceiling);
# imported last and re-exported, so `base._refusal_class` stays the one address.
from .refusal import (  # noqa: E402, F401
    _refusal_class,
    _retry_seconds,
    _words,
    fit_words,
    refusal_sentence,
    spend_capped,
    transient,
    unreachable,
)
