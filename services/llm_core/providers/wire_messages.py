"""The Anthropic Messages wire, shared — a PROTOCOL, not a vendor.

Lifted whole out of `base.py` (2026-09-18, docs/private/ENDPOINT_PLAN.md §6a) with zero behaviour
change: `base.py` sat at the 500-line wall and the second wire (`wire_chat.py`) needs room
beside it. Everything here is spoken by the servers people run themselves (vLLM, llama.cpp,
Ollama, LM Studio, LiteLLM) and by Anthropic; `endpoint.py` and `anthropic.py` post the same
bytes to different hosts with different headers. A second copy would be where the two
silently drift, so the request builder and the reply parser are written once and the
caller supplies the two things that actually differ: WHERE it goes and HOW it authenticates.

What stays in `base.py` is the vocabulary every wire shares — the result types, the named
refusals, the host table, the bounded POST — and `spent_thinking`, which the two FACADES call
for every wire alike.
"""

import json

from . import sse
from .base import CompletionResult, RoundResult, VendorRefused, _who
from .vendor_http import CACHE_CONTROL, cached_prefix


def _plain_prefix(system, tools=None):
    """`cached_prefix`'s shape WITHOUT the Anthropic-only breakpoints.

    Same keys, same `tools=None` means send no key at all rule — only the `cache_control`
    entries are gone, because a server that does not implement them answers 400 for the
    whole request rather than ignoring what it does not know."""
    out = {}
    if system:
        out['system'] = system
    if tools is not None:
        out['tools'] = [dict(t) for t in tools]
    return out


MALFORMED_TOOL_CALL = (
    '{who} returned a tool call missing its {missing} — its tool translation is broken. '
    'Put LiteLLM in front of it, or use a server that can.'
)


def _tool_calls(provider, body):
    """`tool_use` blocks as calls; one missing `id`/`name` is a refusal, not a `KeyError` (D4)."""
    calls = []
    for b in body.get('content', []):
        if b.get('type') != 'tool_use':
            continue
        missing = [k for k in ('id', 'name') if not b.get(k)]
        if missing:
            raise VendorRefused(
                provider,
                MALFORMED_TOOL_CALL.format(who=_who(provider), missing=' and '.join(missing)),
            )
        calls.append({'id': b['id'], 'name': b['name'], 'input': b.get('input') or {}})
    return calls


# ── the Anthropic Messages wire, shared ──────────────────────────────────────────
#
# It lives here rather than in anthropic.py because it is a PROTOCOL, not a vendor: the
# servers people run themselves (vLLM, llama.cpp's llama-server, Ollama, LM Studio,
# LiteLLM) speak this same wire, and `endpoint.py` posts the same bytes to a different
# host with different headers. A second copy would be where the two silently drift, and
# the drift would only surface as a payload someone's own server rejects — so the
# request builder and the reply parser are written once and the caller supplies the two
# things that actually differ: WHERE it goes and HOW it authenticates.


def _messages_complete(
    provider,
    base,
    headers,
    model,
    system,
    prompt,
    max_tokens,
    timeout,
    transport,
    json_schema,
    *,
    cache=True,
    extra=None,
    stream=None,
):
    """One completion on the Messages wire. `base` is a resolved host, no path. `extra` is
    what the VENDOR module composed for its own quirks (anthropic's thinking) — merged verbatim.

    `cache` IS THE VENDOR'S CALL, NOT THIS FUNCTION'S. Prompt-cache breakpoints
    (`cache_control`) are an Anthropic extension, and this wire is spoken by servers that
    are not Anthropic. Groq answers a request carrying them with
    `400 property 'cache_control' is unsupported` -- so the markers that make one vendor
    cheaper make another vendor's server unreachable. Each vendor module passes its own
    answer rather than this shared helper guessing from a name (the seam rule
    `test_registry_contract` enforces next door)."""
    tools = None
    if json_schema:
        # Anthropic's structured-output idiom: one forced tool whose input IS the shape.
        tools = [{'name': 'emit', 'description': 'Emit the answer.', 'input_schema': json_schema}]
    # One call, one reply: the prefix is marked, the tail is not — an automatic breakpoint
    # on a prompt nothing re-sends is a write no one reads.
    payload = {
        'model': model,
        'max_tokens': max_tokens,
        'messages': [{'role': 'user', 'content': prompt}],
        **(cached_prefix(system, tools) if cache else _plain_prefix(system, tools)),
        **(extra or {}),
    }
    if json_schema:
        payload['tool_choice'] = {'type': 'tool', 'name': 'emit'}
    body = sse.answer(
        provider, base + '/v1/messages', headers, payload, timeout, transport, assembled,
        stream=stream, forced_shape=bool(json_schema),
    )  # fmt: skip
    text = ''.join(b.get('text', '') for b in body.get('content', []) if b.get('type') == 'text')
    if json_schema:
        for b in body.get('content', []):
            if b.get('type') == 'tool_use' and b.get('name') == 'emit':
                text = json.dumps(b.get('input') or {})
    usage = body.get('usage', {})
    return CompletionResult(
        text,
        body.get('model', model),
        usage.get('input_tokens', 0),
        usage.get('output_tokens', 0),
        body.get('stop_reason') or '',
        cache_read=usage.get('cache_read_input_tokens', 0),
        cache_write=usage.get('cache_creation_input_tokens', 0),
    )


def _messages_round(
    provider,
    base,
    headers,
    model,
    messages,
    tools,
    system,
    max_tokens,
    timeout,
    transport,
    *,
    cache=True,
    extra=None,
    stream=None,
):
    """One tool round on the Messages wire — the canonical transcript IS this wire's.

    `cache` as in `_messages_complete`: the breakpoints are an Anthropic extension and a
    server that does not know them REFUSES the whole request rather than ignoring them."""
    cleaned = [
        {
            'role': m['role'],
            'content': m['content']
            if isinstance(m['content'], str)
            else [{k: v for k, v in b.items() if not k.startswith('_')} for b in m['content']],
        }
        for m in messages
    ]
    # Three breakpoints of the four: the last tool and the last system block (the static
    # prefix, re-read every round) plus the top-level automatic one, which the API moves
    # forward along the transcript as the loop grows.
    payload = {
        'model': model,
        'max_tokens': max_tokens,
        'messages': cleaned,
        **({'cache_control': dict(CACHE_CONTROL)} if cache else {}),
        **(cached_prefix(system, tools) if cache else _plain_prefix(system, tools)),
        **(extra or {}),
    }
    body = sse.answer(
        provider, base + '/v1/messages', headers, payload, timeout, transport, assembled,
        stream=stream,
    )  # fmt: skip
    text = ''.join(b.get('text', '') for b in body.get('content', []) if b.get('type') == 'text')
    calls = _tool_calls(provider, body)
    usage = body.get('usage', {})
    return RoundResult(
        text,
        calls,
        body.get('stop_reason') or ('tool_use' if calls else 'end_turn'),
        body.get('model', model),
        usage.get('input_tokens', 0),
        usage.get('output_tokens', 0),
        cache_read=usage.get('cache_read_input_tokens', 0),
        cache_write=usage.get('cache_creation_input_tokens', 0),
    )


def assembled(provider, events):
    """The streamed events as the one reply the whole-answer parser reads: each content block
    started, filled (`text_delta`, `thinking_delta`, `input_json_delta` — a tool call's input
    arrives as pieces of JSON) and put back in index order, with the stop reason and the usage
    that `message_start` and `message_delta` carry between them."""
    blocks, body, usage, done = {}, {}, {}, False
    for event in events:
        kind = event.get('type')
        if kind == 'error':
            raise sse.broke_off(provider, event.get('error') or {})
        if kind == 'message_start':
            message = event.get('message') or {}
            if message.get('model'):
                body['model'] = message['model']
            usage.update({k: v for k, v in (message.get('usage') or {}).items() if v is not None})
        elif kind == 'content_block_start':
            blocks[event.get('index', len(blocks))] = dict(event.get('content_block') or {})
        elif kind == 'content_block_delta':
            delta = event.get('delta') or {}
            block = blocks.setdefault(event.get('index', 0), {'type': 'text', 'text': ''})
            if delta.get('type') == 'text_delta':
                block['text'] = block.get('text', '') + delta.get('text', '')
            elif delta.get('type') == 'thinking_delta':
                block['thinking'] = block.get('thinking', '') + delta.get('thinking', '')
            elif delta.get('type') == 'input_json_delta':
                block['_json'] = block.get('_json', '') + delta.get('partial_json', '')
        elif kind == 'message_delta':
            stop = (event.get('delta') or {}).get('stop_reason')
            if stop:
                body['stop_reason'] = stop
            usage.update({k: v for k, v in (event.get('usage') or {}).items() if v is not None})
        elif kind == 'message_stop':
            done = True
    if not done and 'stop_reason' not in body:
        raise sse.cut_short(provider)
    content = []
    for i in sorted(blocks):
        block = blocks[i]
        if '_json' in block:
            raw = block.pop('_json')
            try:
                block['input'] = json.loads(raw) if raw.strip() else block.get('input') or {}
            except ValueError:
                block['input'] = {'_unparsed': raw}
        content.append(block)
    return {**body, 'content': content, 'usage': usage}
