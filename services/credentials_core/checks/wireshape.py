"""Requests built and replies read the way the real calls build and read them, on both wires.

Transcripts are canonical (Messages-shaped) and go through the real chat translator
(`llm_core.providers.wire_chat.to_chat_messages` / `_tools_param`) on the chat wire, so a
check fails exactly where a real turn would. No `tool_choice`, no sampling params and no
`cache_control` — real rounds send none of them to a server the user runs.
"""

import json
from typing import NamedTuple

from llm_core.providers import wire_chat


class Call(NamedTuple):
    id: str
    name: str
    #: The arguments as the model wrote them (a JSON string on chat, an object on Messages).
    raw: object
    #: The arguments as an object, or None when they do not parse to one.
    args: dict | None


class Reply(NamedTuple):
    text: str
    calls: tuple
    stop: str
    exhausted: bool
    in_tokens: int | None
    out_tokens: int | None
    #: The model thought before it answered (a thinking block, or chat's reasoning field).
    thought: bool = False


#: The chat wire's field for a model's thinking, on a message or a delta; servers spell it both ways.
REASONING_KEYS = ('reasoning_content', 'reasoning')


def payload(chat, model, messages, *, system='', tools=None, max_tokens=1500, stream=False):
    if chat:
        out = {
            'model': model,
            'messages': wire_chat.to_chat_messages(messages, system),
            'max_tokens': max_tokens,
        }
        if tools:
            out['tools'] = wire_chat._tools_param(tools)
    else:
        out = {'model': model, 'max_tokens': max_tokens, 'messages': messages}
        if system:
            out['system'] = system
        if tools:
            out['tools'] = [dict(t) for t in tools]
    if stream:
        out['stream'] = True
    return out


def parse(parsed, chat):
    """A parsed JSON body → `Reply`, or None when it is not a model reply at all."""
    if not isinstance(parsed, dict):
        return None
    usage = parsed.get('usage') if isinstance(parsed.get('usage'), dict) else {}
    if chat:
        choices = parsed.get('choices')
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return None
        msg = choices[0].get('message')
        if not isinstance(msg, dict):
            return None
        calls = tuple(_chat_call(c) for c in msg.get('tool_calls') or () if isinstance(c, dict))
        stop = str(choices[0].get('finish_reason') or '')
        return Reply(
            _text(msg.get('content')),
            calls,
            stop,
            stop == 'length',
            prompt_in(usage, chat=True),
            _int(usage.get('completion_tokens')),
            any(msg.get(k) for k in REASONING_KEYS),
        )
    content = parsed.get('content')
    if not isinstance(content, list):
        return None
    blocks = [b for b in content if isinstance(b, dict)]
    stop = str(parsed.get('stop_reason') or '')
    return Reply(
        ''.join(str(b.get('text') or '') for b in blocks if b.get('type') == 'text'),
        tuple(_messages_call(b) for b in blocks if b.get('type') == 'tool_use'),
        stop,
        stop == 'max_tokens',
        prompt_in(usage, chat=False),
        _int(usage.get('output_tokens')),
        any(b.get('type') == 'thinking' for b in blocks),
    )


def from_events(events, chat):
    """A stream's events → `(Reply | None, content_events, ended)`. `ended` is the wire's own
    end marker (`[DONE]` / `message_stop`); content events are the ones that carried text
    or tool-call fragments."""
    text, calls, stop, content, ended, thought = [], {}, '', 0, False, False
    in_tokens = out_tokens = None
    for e in events:
        if e == '[DONE]':
            ended = True
            continue
        if not isinstance(e, dict):
            continue
        if chat:
            usage = e.get('usage') if isinstance(e.get('usage'), dict) else {}
            in_tokens = prompt_in(usage, chat=True) or in_tokens
            out_tokens = _int(usage.get('completion_tokens')) or out_tokens
            for choice in e.get('choices') or ():
                if not isinstance(choice, dict):
                    continue
                delta = choice.get('delta') if isinstance(choice.get('delta'), dict) else {}
                thought = thought or any(delta.get(k) for k in REASONING_KEYS)
                if delta.get('content'):
                    text.append(str(delta['content']))
                    content += 1
                for frag in delta.get('tool_calls') or ():
                    if not isinstance(frag, dict):
                        continue
                    content += 1
                    slot = calls.setdefault(frag.get('index', len(calls)), ['', '', ''])
                    fn = frag.get('function') if isinstance(frag.get('function'), dict) else {}
                    slot[0] = slot[0] or str(frag.get('id') or '')
                    slot[1] = slot[1] or str(fn.get('name') or '')
                    slot[2] += str(fn.get('arguments') or '')
                stop = str(choice.get('finish_reason') or stop)
            continue
        kind = e.get('type')
        if kind == 'message_stop':
            ended = True
        elif kind == 'message_start':
            usage = (e.get('message') or {}).get('usage') or {}
            in_tokens = prompt_in(usage, chat=False)
        elif kind == 'content_block_start':
            block = e.get('content_block') or {}
            thought = thought or block.get('type') == 'thinking'
            if block.get('type') == 'tool_use':
                calls[e.get('index', len(calls))] = [block.get('id', ''), block.get('name', ''), '']
        elif kind == 'content_block_delta':
            delta = e.get('delta') or {}
            if delta.get('type') == 'text_delta' and delta.get('text'):
                text.append(str(delta['text']))
                content += 1
            elif delta.get('type') == 'input_json_delta':
                calls.setdefault(e.get('index', len(calls)), ['', '', ''])[2] += str(
                    delta.get('partial_json') or ''
                )
                content += 1
        elif kind == 'message_delta':
            stop = str((e.get('delta') or {}).get('stop_reason') or stop)
            out_tokens = _int((e.get('usage') or {}).get('output_tokens')) or out_tokens
    if not events:
        return None, 0, False
    reply = Reply(
        ''.join(text),
        tuple(Call(i, n, raw, _object(raw)) for i, n, raw in calls.values()),
        stop,
        stop in ('length', 'max_tokens'),
        in_tokens,
        out_tokens,
        thought,
    )
    return reply, content, ended


def shown(reply):
    """The parsed fields of a reply, and nothing else — what "What came back" may hold."""
    out = {'text': reply.text, 'stop': reply.stop}
    if reply.calls:
        out['tool_calls'] = [{'name': c.name, 'arguments': c.raw} for c in reply.calls]
    if reply.in_tokens or reply.out_tokens:
        out['tokens'] = {'in': reply.in_tokens, 'out': reply.out_tokens}
    return out


def _chat_call(c):
    fn = c.get('function') if isinstance(c.get('function'), dict) else {}
    raw = fn.get('arguments')
    return Call(str(c.get('id') or ''), str(fn.get('name') or ''), raw, _object(raw))


def _messages_call(b):
    raw = b.get('input')
    return Call(str(b.get('id') or ''), str(b.get('name') or ''), raw, _object(raw))


def _object(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            loaded = json.loads(raw or '{}')
        except ValueError:
            return None
        return loaded if isinstance(loaded, dict) else None
    return None


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return ''.join(str(p.get('text') or '') for p in content if isinstance(p, dict))
    return ''


def prompt_in(usage, *, chat):
    """Every prompt token the server read, cached ones included (H2): on the Messages wire
    `input_tokens` excludes the cache (`cache_read_input_tokens`, `cache_creation_input_tokens`);
    on Chat Completions `prompt_tokens` should include `prompt_tokens_details.cached_tokens`, and
    a server whose count is smaller than its own cached figure is read by the larger."""
    if not isinstance(usage, dict):
        return None
    if chat:
        details = usage.get('prompt_tokens_details')
        cached = _int(details.get('cached_tokens')) if isinstance(details, dict) else None
        counted = _int(usage.get('prompt_tokens'))
        if counted is None:
            return cached
        return max(counted, cached or 0)
    parts = [_int(usage.get(k)) for k in
             ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')]  # fmt: skip
    return sum(p for p in parts if p) if any(p is not None for p in parts) else None


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
