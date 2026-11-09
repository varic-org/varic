"""The openai wire: one completion, one tool round.

Everything this repo knows about openai's HTTP quirks lives here and nowhere
else. Add a vendor by writing this file and adding a row to registry.py.
"""

from . import wire_chat
from .base import _base_url


def _url(base_url):
    return _base_url('openai', base_url) + wire_chat.CHAT_PATH


def _headers(api_key):
    return {'Authorization': f'Bearer {api_key}'}


def _complete_openai(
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
    # The tool-FREE completion is where a surface's effort can ride on this wire (the tool
    # round below cannot — see its comment). Nothing sent means the server's own default
    # (`medium` per the catalog), which is what ran before this existed.
    return wire_chat.complete(
        'openai',
        _url(base_url),
        _headers(api_key),
        model,
        system,
        prompt,
        max_tokens,
        timeout,
        transport,
        json_schema,
        reasoning_effort=effort,
    )


def _round_openai(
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
    # The gpt-5.x family REFUSES function tools with reasoning enabled on
    # /v1/chat/completions (400, learned from a real run 2026-09-05; RE-MEASURED
    # 2026-09-18 on gpt-5.6-luna: `reasoning_effort: low` + tools → 400 "Function tools
    # with reasoning_effort are not supported … use /v1/responses or set
    # reasoning_effort to 'none'"). Tool rounds therefore run reasoning-off WHATEVER
    # `effort` the surface asked for; reasoning WITH tools needs the /v1/responses API —
    # a recorded follow-up, not a silent degrade: the model still answers, it just
    # doesn't extended-think between tool calls. A decision with a cause, not a default.
    return wire_chat.round_(
        'openai',
        _url(base_url),
        _headers(api_key),
        model,
        messages,
        tools,
        system,
        max_tokens,
        timeout,
        transport,
        reasoning_effort='none',
    )
