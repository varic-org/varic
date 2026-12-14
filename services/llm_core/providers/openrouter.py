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
"""

from . import wire_chat
from .base import _base_url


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
    )
