"""`resolver_core.seams.ModelRunner`s: `vendor_tools.tool_round` for any vendor, and the
Anthropic SDK for Claude, which keeps its prompt-cache breakpoints and retry budget.

The cloud plane's transport, and nothing more. The vendor is the one the step's model (or
the project default) belongs to, elected by `utility_llm.route` and handed in here; the
user's own server is dialled at its address only for a model that passed Test server
(`vendor_route.target`, D5). `resolver_core` owns the loop, the tool
dispatch, the step budget and the banding; this file owns turning a transcript into one API
call and the reply back into `(text, calls)` — plus the one thing `seams.ModelRunner` says
a transport must own, which is the RETRY BUDGET (`MAX_RETRIES` below).

Two conversions are doing real work here and both were bugs waiting to happen:

  * `ToolSpec.schema` is a LOOSE map (`{'pattern': 'str', 'limit': 'int?'}`), not JSON
    Schema. It is that shape because the CLI runner renders it as prose. Anthropic wants
    real JSON Schema with a `required` list, so `_input_schema` derives one — the `?`
    suffix is the only optionality marker and it is stripped from the type.
  * `Turn` has NO call_id on the tool-result side, only on the call. The API insists a
    `tool_result` block name the `tool_use` id it answers. So tool results are paired
    POSITIONALLY with the calls of the assistant turn immediately before them, which is
    exactly the order `resolve._run_loop` appends them in. A mispairing here is a 400
    from the API, never a silently wrong answer.
  * `Turn.images` are raw BYTES, because `resolver_core` must not know what a wire looks
    like. Anthropic wants base64 in a content block, so the encode happens here — at the
    one boundary that has already decided which API it is talking to.
"""

import base64
import json
import logging
import time

from llm_core import vendor_http, vendor_tools

logger = logging.getLogger('varic.devtools')

# The resolver is a search loop, not a writer: turns are short and the budget is the step
# count, not the token count. 1500 matches agentbuilder/llm.py's agent step.
MAX_TOKENS = 1500
#: The statuses worth one more attempt: the vendor was busy or briefly down. A 400/401/403/
#: 404 is never retried — trying again spends money to be told the same thing.
_TRANSIENT = frozenset({408, 409, 429})

# HOW MANY TIMES ONE TURN MAY BE RETRIED, stated here: a build spends dozens of these calls
# and a 429 or a 5xx on any one of them is ordinary. 2 retries is 3 attempts: enough to ride
# out a blip, small enough that an unhealthy vendor fails the mark quickly — and
# `extension_resolve.resolve_route` then records that one mark and carries on.
MAX_RETRIES = 2


def _input_schema(spec) -> dict:
    """`{'path': 'str', 'start': 'int?'}` -> JSON Schema with a `required` list."""
    properties, required = {}, []
    for name, declared in (spec.schema or {}).items():
        raw = str(declared)
        optional = raw.endswith('?')
        kind = raw[:-1] if optional else raw
        properties[name] = {'type': 'integer' if kind == 'int' else 'string'}
        if not optional:
            required.append(name)
    return {'type': 'object', 'properties': properties, 'required': required}


def _image_block(shot) -> dict:
    """One `seams.Shot` -> one Anthropic image block.

    `media_type` is the SNIFFED type off the host's store, never the client's claim: the
    API validates the bytes against the type it was given and a mislabelled image is a 400
    that fails the whole turn, taking the search down with it.
    """
    return {
        'type': 'image',
        'source': {
            'type': 'base64',
            'media_type': shot.media_type,
            'data': base64.standard_b64encode(shot.data).decode('ascii'),
        },
    }


def _messages(transcript) -> list:
    """resolver_core Turns -> Anthropic messages, pairing tool results by position."""
    messages: list = []
    pending: list = []  # call ids from the most recent assistant turn, in order
    for turn in transcript:
        if turn.role == 'user':
            if turn.images:
                # IMAGES FIRST, then the text that refers to them. Anthropic's own guidance,
                # and it matches how the brief is written: "the images attached to this
                # message" reads as a forward reference if the picture comes after.
                content = [_image_block(shot) for shot in turn.images]
                if turn.text:
                    content.append({'type': 'text', 'text': turn.text})
                messages.append({'role': 'user', 'content': content})
                continue
            messages.append({'role': 'user', 'content': turn.text})
        elif turn.role == 'assistant':
            content = []
            if turn.text:
                content.append({'type': 'text', 'text': turn.text})
            pending = []
            for call in turn.calls:
                call_id = call.call_id or f'call_{len(messages)}_{len(pending)}'
                pending.append(call_id)
                content.append(
                    {
                        'type': 'tool_use',
                        'id': call_id,
                        'name': call.name,
                        'input': call.args if isinstance(call.args, dict) else {},
                    }
                )
            messages.append(
                {'role': 'assistant', 'content': content or [{'type': 'text', 'text': '…'}]}
            )
        else:
            call_id = pending.pop(0) if pending else f'call_orphan_{len(messages)}'
            block = {'type': 'tool_result', 'tool_use_id': call_id, 'content': turn.tool_result}
            # Consecutive tool turns answer ONE assistant turn and must ride in ONE user
            # message: a tool_result in its own message after another tool_result is a 400.
            if (
                messages
                and messages[-1]['role'] == 'user'
                and isinstance(messages[-1].get('content'), list)
            ):
                messages[-1]['content'].append(block)
            else:
                messages.append({'role': 'user', 'content': [block]})
    return messages


def _transient(exc) -> bool:
    status = getattr(exc, 'status', None)
    return status in _TRANSIENT or (isinstance(status, int) and status >= 500)


class VendorModelRunner:
    """One stateless turn per call, as `seams.ModelRunner` requires, on `provider`'s wire.
    `base_url` is the user's own server, None for a hosted vendor."""

    def __init__(self, provider: str, model: str, api_key: str, base_url=None):
        self.provider, self.model, self.api_key, self.base_url = provider, model, api_key, base_url

    def run_turn(self, *, system, transcript, tools):
        from resolver_core.seams import ModelReply, ToolCall

        specs = [
            {'name': t.name, 'description': t.description, 'input_schema': _input_schema(t)}
            for t in tools
        ]
        for attempt in range(MAX_RETRIES + 1):
            try:
                result = vendor_tools.tool_round(
                    self.provider,
                    self.model,
                    self.api_key,
                    _messages(transcript),
                    specs,
                    system=system,
                    max_tokens=MAX_TOKENS,
                    base_url=self.base_url,
                )
                break
            except vendor_tools.VendorRefused as exc:
                if attempt == MAX_RETRIES or not _transient(exc):
                    raise
                time.sleep(2**attempt)
        calls = tuple(
            ToolCall(
                name=c['name'],
                args=c['input'] if isinstance(c['input'], dict) else {},
                call_id=c['id'],
            )
            for c in result.tool_calls
        )
        return ModelReply(text=result.text or '', calls=calls)


class AnthropicModelRunner:
    """The Claude leg: the SDK (its own retry budget, `MAX_RETRIES`) with prompt-cache
    breakpoints the tool-round wire does not place. One stateless turn per call."""

    def __init__(self, api_key: str, model: str = ''):
        self.api_key = api_key
        self.model = model

    def run_turn(self, *, system, transcript, tools):
        from resolver_core.seams import ModelReply, ToolCall

        client = vendor_http.anthropic_client(self.api_key, max_retries=MAX_RETRIES)
        # Dozens of turns over one system prompt and one tool list with a growing
        # transcript: the static prefix carries explicit breakpoints, the transcript the
        # automatic one, so each turn reads what the last one wrote.
        response = client.messages.create(
            model=self.model,
            max_tokens=MAX_TOKENS,
            messages=_messages(transcript),
            cache_control=dict(vendor_http.CACHE_CONTROL),
            **vendor_http.cached_prefix(
                system,
                [
                    {
                        'name': t.name,
                        'description': t.description,
                        'input_schema': _input_schema(t),
                    }
                    for t in tools
                ],
            ),
        )
        text, calls = [], []
        for block in response.content or []:
            kind = getattr(block, 'type', '')
            if kind == 'text':
                text.append(getattr(block, 'text', ''))
            elif kind == 'tool_use':
                args = getattr(block, 'input', None)
                calls.append(
                    ToolCall(
                        name=getattr(block, 'name', ''),
                        args=args if isinstance(args, dict) else json.loads(args or '{}'),
                        call_id=getattr(block, 'id', ''),
                    )
                )
        return ModelReply(text='\n'.join(t for t in text if t), calls=tuple(calls))
