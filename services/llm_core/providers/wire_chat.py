"""The OpenAI-compatible chat-completions wire, shared — the SECOND protocol.
Lifted out of `openai.py` (2026-09-18) and parameterised on the
three things that differ between OpenAI and a server the user runs: the host, the headers,
and the reasoning policy. vLLM, llama.cpp, MLX and LM Studio serve this wire natively, and
unlike the Messages wire it is where thinking is CONTROLLABLE on open-weight servers
(`reasoning_effort`, `chat_template_kwargs.enable_thinking` — plan §8.6).

Wire constants are named by ROUTE, never by vendor — the same rule
`credentials_core/tests/test_registry_contract.py` holds next door.
"""

import json

from .. import usage_tap
from . import sse
from .base import (
    Blip,
    CompletionResult,
    RoundResult,
    VendorRefused,
    _who,
    refusal_sentence,
    transient,
)
from .vendor_http import CACHE_CONTROL

#: The route, off a resolved host.
CHAT_PATH = '/v1/chat/completions'


def _refuse_error_body(provider, body):
    """A 200 that is an error: a gateway answers 200 and reports its upstream's failure in
    the body, as a top-level `error` or on the choice (`finish_reason: error`). Read as the
    refusal it is, so its class and the gateway's own words reach the person."""
    first = (body.get('choices') or [{}])[0]
    error = body.get('error') or first.get('error')
    if not error and first.get('finish_reason') != 'error':
        return
    error = error if isinstance(error, dict) else {'message': str(error or '')}
    code = error.get('code')
    code = int(code) if str(code).isdigit() else None
    kind, said = refusal_sentence(provider, code, error)
    if not kind and code is None:
        raise sse.broke_off(provider, error)
    raise (Blip if transient(code, kind) else VendorRefused)(provider, said, status=code)


def to_chat_messages(messages, system):
    """The canonical (Messages-shaped) transcript in this wire's shape: tool results become
    `role: tool` entries that directly follow the assistant's `tool_calls` (this wire requires
    that order), images ride as data-URI parts, text-only stays the plain string form."""
    out = [{'role': 'system', 'content': system}] if system else []
    for m in messages:
        content = m['content']
        if isinstance(content, str):
            out.append({'role': m['role'], 'content': content})
            continue
        texts = [b['text'] for b in content if b.get('type') == 'text']
        uses = [b for b in content if b.get('type') == 'tool_use']
        results = [b for b in content if b.get('type') == 'tool_result']
        images = [b for b in content if b.get('type') == 'image']
        if m['role'] == 'assistant':
            entry = {'role': 'assistant', 'content': '\n'.join(texts) or None}
            if uses:
                entry['tool_calls'] = [
                    {
                        'id': b['id'],
                        'type': 'function',
                        'function': {
                            'name': b['name'],
                            'arguments': json.dumps(b.get('input') or {}),
                        },
                    }
                    for b in uses
                ]
            out.append(entry)
        else:
            # A canonical user message: tool results become role:'tool' entries first
            # (openai requires them to directly follow the assistant tool_calls), then
            # any plain text rides as a normal user message.
            for b in results:
                out.append(
                    {
                        'role': 'tool',
                        'tool_call_id': b['tool_use_id'],
                        'content': b.get('content') or '',
                    }
                )
            if texts or images:
                # Images ride as data-URI parts beside the text (the multimodal user
                # message shape); text-only stays the plain string form above.
                if images:
                    parts = [
                        {
                            'type': 'image_url',
                            'image_url': {
                                'url': 'data:%s;base64,%s'
                                % (b['source']['media_type'], b['source']['data'])
                            },
                        }
                        for b in images
                    ] + [{'type': 'text', 'text': '\n'.join(texts) or ' '}]
                    out.append({'role': 'user', 'content': parts})
                else:
                    out.append({'role': 'user', 'content': '\n'.join(texts)})
    return out


def _cached(payload, cache):
    """`payload` with the prompt-cache markers `cache` names — the CALLER'S answer to whether
    this destination takes them (`openrouter.cache_breakpoints`); `()` changes nothing.
    `system`: the system message as one text block carrying the marker, which caches the tools
    and instructions before it. `auto`: the top-level breakpoint the gateway moves along the
    transcript, so each round re-reads the previous round's prefix."""
    if 'system' in cache:
        for m in payload['messages'][:1]:
            if m['role'] == 'system':
                text = m['content']
                m['content'] = [
                    {'type': 'text', 'text': text, 'cache_control': dict(CACHE_CONTROL)}
                ]
    if 'auto' in cache:
        payload['cache_control'] = dict(CACHE_CONTROL)
    return payload


def _counts(usage):
    """`(uncached input, cache read, cache write)` off a `usage` block. This wire's
    `prompt_tokens` INCLUDES the cached part; the result types keep the three disjoint, so the
    cached counts come out of it. None for a count the server did not report."""
    details = usage.get('prompt_tokens_details') or {}
    read, write = details.get('cached_tokens'), details.get('cache_write_tokens')
    prompt = usage.get('prompt_tokens', 0)
    return max(prompt - (read or 0) - (write or 0), 0), read, write


def _tools_param(tools):
    """Our tool definitions in this wire's `function` envelope. An empty array is a 400
    here ("[] is too short"), so the caller omits the key for a tool-free round."""
    return [
        {
            'type': 'function',
            'function': {
                'name': t['name'],
                'description': t.get('description', ''),
                'parameters': t['input_schema'],
            },
        }
        for t in tools
    ]


def complete(
    provider,
    url,
    headers,
    model,
    system,
    prompt,
    max_tokens,
    timeout,
    transport,
    json_schema=None,
    *,
    max_tokens_key='max_completion_tokens',
    reasoning_effort='',
    extra=None,
    stream=None,
    cache=(),
):
    """One completion. `max_tokens_key` is the caller's: OpenAI's gpt-5.x take only the new
    spelling, the servers people run all take the old one and some take nothing else.
    `reasoning_effort` and `extra` are the caller's policy — nothing is invented here.
    `stream` is the host to stream for (`sse.answer`); None posts and reads the reply whole."""
    messages = ([{'role': 'system', 'content': system}] if system else []) + [
        {'role': 'user', 'content': prompt}
    ]
    payload = _cached(
        {'model': model, 'messages': messages, max_tokens_key: max_tokens, **(extra or {})}, cache
    )
    if reasoning_effort:
        payload['reasoning_effort'] = reasoning_effort
    if json_schema:
        payload['response_format'] = {
            'type': 'json_schema',
            'json_schema': {'name': 'shaped', 'strict': True, 'schema': json_schema},
        }
    body = sse.answer(
        provider, url, headers, payload, timeout, transport, assembled,
        stream=stream, forced_shape=bool(json_schema),
    )  # fmt: skip
    _refuse_error_body(provider, body)
    choices = body.get('choices') or []
    if not choices:
        raise VendorRefused(provider, f'{_who(provider)} returned no choices — retry.')
    usage = body.get('usage') or {}
    fresh, read, write = _counts(usage)
    return CompletionResult(
        (choices[0].get('message') or {}).get('content') or '',
        body.get('model', model),
        fresh,
        usage.get('completion_tokens', 0),
        choices[0].get('finish_reason') or '',
        cache_read=read,
        cache_write=write,
        cost=usage_tap.billed(usage),
    )


def round_(
    provider,
    url,
    headers,
    model,
    messages,
    tools,
    system,
    max_tokens,
    timeout,
    transport,
    *,
    max_tokens_key='max_completion_tokens',
    reasoning_effort='',
    extra=None,
    stream=None,
    cache=(),
):
    """One tool round: the canonical transcript translated in, a `RoundResult` out."""
    payload = _cached(
        {
            'model': model,
            'messages': to_chat_messages(messages, system),
            max_tokens_key: max_tokens,
            **(extra or {}),
        },
        cache,
    )
    if reasoning_effort:
        payload['reasoning_effort'] = reasoning_effort
    if tools:
        payload['tools'] = _tools_param(tools)
    body = sse.answer(provider, url, headers, payload, timeout, transport, assembled, stream=stream)
    _refuse_error_body(provider, body)
    choices = body.get('choices') or []
    if not choices:
        raise VendorRefused(provider, f'{_who(provider)} returned no choices — retry.')
    msg = choices[0].get('message') or {}
    calls = []
    for c in msg.get('tool_calls') or []:
        fn = c.get('function') or {}
        try:
            args = json.loads(fn.get('arguments') or '{}')
        except ValueError:
            args = {'_unparsed': fn.get('arguments') or ''}
        calls.append({'id': c.get('id') or '', 'name': fn.get('name') or '', 'input': args})
    usage = body.get('usage') or {}
    fresh, read, write = _counts(usage)
    finish = choices[0].get('finish_reason') or ''
    return RoundResult(
        msg.get('content') or '',
        calls,
        'tool_use' if calls else (finish or 'end_turn'),
        body.get('model', model),
        fresh,
        usage.get('completion_tokens', 0),
        cache_read=read,
        cache_write=write,
        cost=usage_tap.billed(usage),
    )


def assembled(provider, events):
    """The streamed chunks as the one reply the whole-answer parser reads: `delta.content`
    joined, tool calls put back together by `index` (their `arguments` arrive in pieces), the
    last `finish_reason`, and the `usage` the final chunk carries. Reasoning deltas
    (`reasoning`, `reasoning_content`) are not the answer and are dropped, as the whole reply's
    `reasoning_content` is."""
    text, calls, model, usage, finish = [], {}, None, {}, None
    for event in events:
        if event.get('error'):
            raise sse.broke_off(provider, event['error'])
        model = event.get('model') or model
        usage = event.get('usage') or usage
        for choice in event.get('choices') or ():
            delta = choice.get('delta') or {}
            if delta.get('content'):
                text.append(delta['content'])
            for frag in delta.get('tool_calls') or ():
                index = frag.get('index')
                if index is None:  # a server that sends each call whole, unnumbered
                    index = len(calls) if frag.get('id') or not calls else max(calls)
                slot = calls.setdefault(
                    index, {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}}
                )
                fn = frag.get('function') or {}
                slot['id'] = frag.get('id') or slot['id']
                slot['function']['name'] = fn.get('name') or slot['function']['name']
                args = fn.get('arguments') or ''
                slot['function']['arguments'] += args if isinstance(args, str) else json.dumps(args)
            finish = choice.get('finish_reason') or finish
    if finish is None:
        raise sse.cut_short(provider)
    message = {'role': 'assistant', 'content': ''.join(text) or None}
    if calls:
        message['tool_calls'] = [calls[i] for i in sorted(calls)]
    body = {'choices': [{'message': message, 'finish_reason': finish}], 'usage': usage}
    return {**body, 'model': model} if model else body
