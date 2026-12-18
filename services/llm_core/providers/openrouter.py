"""The OpenRouter wire: one completion, one tool round, on chat-completions.

A gateway: its models are its own list (`<vendor>/<model>`), reached at one fixed address
on the project's OpenRouter key. The id arrives here already in OpenRouter's own form — the
facade takes our `openrouter/` prefix off once (`vendor_complete.wire_model`) — and is sent
as it is.

NO REASONING LEVEL IS SENT, on either leg. What a model behind the gateway accepts differs
row by row and nothing here knows which; the surface's `effort` is taken and dropped, so the
model runs at its own default.

Nothing is sent to ask for usage: OpenRouter always returns it, `usage.cost` included (the
USD billed — a gateway model has no catalog price, so `wire_chat` reads that instead).

PROMPT-CACHE BREAKPOINTS go only where the gateway documents them (`cache_breakpoints`).
Every other model behind it caches on its own (OpenAI, DeepSeek, Kimi, GLM, Grok) or not at
all, and a marker a provider does not know is a 400 on some of them.
"""

from urllib.parse import urlsplit

from . import wire_chat
from .base import _base_url

#: Which markers each model family takes, by OpenRouter's caching docs. Claude takes the
#: system block plus the top-level automatic breakpoint, which advances along the transcript
#: as a loop grows; Gemini takes per-block markers only (and reads just the last one).
_BREAKPOINTS = {
    'anthropic/': ('system', 'auto'),
    'google/': ('system',),
}


def cache_breakpoints(provider, base_url, model):
    """Where this call may carry `cache_control`: `()` for nowhere, else the places
    `wire_chat` marks. The gateway is OpenRouter by vendor or by host (a user's server
    pointed at openrouter.ai), and the model a family it passes markers through for."""
    host = urlsplit(base_url or '').hostname or ''
    if provider != 'openrouter' and host != 'openrouter.ai' and not host.endswith('.openrouter.ai'):
        return ()
    return next((v for k, v in _BREAKPOINTS.items() if str(model or '').startswith(k)), ())


def _url(base_url):
    return _base_url('openrouter', base_url) + wire_chat.CHAT_PATH


def _headers(api_key):
    return {'Authorization': f'Bearer {api_key}'}


def _complete_openrouter(
    model,
    api_key,
    system,
    prompt,
    max_tokens,
    timeout,
    transport,
    json_schema=None,
    base_url=None,
    effort='',  # noqa: ARG001 -- see the module docstring
):
    return wire_chat.complete(
        'openrouter',
        _url(base_url),
        _headers(api_key),
        model,
        system,
        prompt,
        max_tokens,
        timeout,
        transport,
        json_schema,
        max_tokens_key='max_tokens',  # the spelling every model behind the gateway takes
        cache=cache_breakpoints('openrouter', base_url, model),
    )


def _round_openrouter(
    model,
    api_key,
    messages,
    tools,
    system,
    max_tokens,
    timeout,
    transport,
    base_url=None,
    effort='',  # noqa: ARG001 -- see the module docstring
):
    return wire_chat.round_(
        'openrouter',
        _url(base_url),
        _headers(api_key),
        model,
        messages,
        tools,
        system,
        max_tokens,
        timeout,
        transport,
        max_tokens_key='max_tokens',
        cache=cache_breakpoints('openrouter', base_url, model),
    )
