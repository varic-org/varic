"""The google wire: one completion, one tool round.

Everything this repo knows about google's HTTP quirks lives here and nowhere
else. Add a vendor by writing this file and adding a row to registry.py.
"""

import json
import re

from .base import (
    CompletionResult,
    RoundResult,
    VendorRefused,
    _base_url,
    _post,
    _refuse_http,
)

#: The Schema fields Gemini's OpenAPI subset HEARS. An ALLOWLIST, after a denylist lost
#: three live runs in one afternoon (2026-09-12, runs 28/30/31): real FastMCP servers
#: ship `$defs`/`$ref`, `type: ['array', 'null']`, `exclusiveMinimum`, `const`, `pattern`,
#: and the next server will ship a key nobody listed. The owned client forwards a
#: server's schema verbatim because Anthropic and OpenAI accept it, so the narrowing is
#: this vendor's quirk and lives here (OWNED_MCP_CLIENT §D6) — for `responseSchema` and
#: for every tool's `parameters` alike.
_FIELDS = frozenset(
    (
        'type',
        'format',
        'description',
        'nullable',
        'enum',
        'properties',
        'required',
        'items',
        'anyOf',
        'minimum',
        'maximum',
        'minItems',
        'maxItems',
        'minLength',
        'maxLength',
        'propertyOrdering',
    )
)
#: A `$ref` already being expanded (a self-referencing model) cannot be inlined: the
#: property is dropped and its parent's description says so. The depth bound is the
#: backstop for a chain of distinct refs.
_REF_DEPTH = 6


def _google_schema(schema):
    """`schema` in the subset Gemini hears, or the input unchanged when it is not a dict.

    `$ref` is resolved inline against `$defs`/`definitions` (bounded depth; a cycle drops
    the property with a note in the parent's description); `type: [X, 'null']` and
    `anyOf: [X, {type: null}]` collapse to `type: X, nullable: true`; `const: c` becomes
    `enum: [c]`; everything else outside `_FIELDS` is dropped. Recurses through
    `properties`, `items` and `anyOf`."""
    if not isinstance(schema, dict):
        return schema
    defs = {**(schema.get('definitions') or {}), **(schema.get('$defs') or {})}
    return _node(schema, defs, ()) or {'type': 'object', 'properties': {}}


def _resolve(ref, defs):
    """`#/$defs/Name` or `#/definitions/Name` → the definition, else None."""
    parts = str(ref).split('/')
    if len(parts) == 3 and parts[0] == '#' and parts[1] in ('$defs', 'definitions'):
        return defs.get(parts[2])
    return None


def _node(node, defs, stack):
    """One schema node in the subset, or None when it cannot be expressed (a `$ref` the
    vendor cannot follow, or a cycle) — the parent decides what to say about the hole.
    `stack` is the refs being expanded above this node."""
    if not isinstance(node, dict):
        return node
    if '$ref' in node:
        ref = node['$ref']
        target = _resolve(ref, defs)
        if target is None or ref in stack or len(stack) >= _REF_DEPTH:
            return None
        merged = {**target, **{k: v for k, v in node.items() if k != '$ref'}}
        return _node(merged, defs, (*stack, ref))
    out = {}
    for key, value in node.items():
        if key == 'const':
            out['enum'] = [value]
        elif key not in _FIELDS:
            continue
        elif key == 'properties' and isinstance(value, dict):
            props, holes = {}, []
            for name, prop in value.items():
                got = _node(prop, defs, stack)
                (props.__setitem__(name, got) if got is not None else holes.append(name))
            out['properties'] = props
            if holes:
                out['description'] = (
                    f'{node.get("description", "")} (omitted: {", ".join(holes)} — a '
                    'self-referencing schema this vendor cannot express)'
                ).strip()
                out['required'] = [r for r in node.get('required') or [] if r not in holes]
        elif key == 'items':
            item = _node(value[0] if isinstance(value, list) and value else value, defs, stack)
            if item is None:
                return None  # an array of the unexpressible is itself a hole
            out['items'] = item
        elif key == 'anyOf' and isinstance(value, list):
            options = [o for o in (_node(v, defs, stack) for v in value) if o is not None]
            nulls = [o for o in options if o.get('type') == 'null']
            options = [o for o in options if o.get('type') != 'null']
            if nulls:
                out['nullable'] = True
            if len(options) == 1:
                out.update({k: v for k, v in options[0].items() if k not in out})
            elif options:
                out['anyOf'] = options
        else:
            out[key] = value
    kind = out.get('type')
    if isinstance(kind, list):
        kinds = [k for k in kind if k != 'null']
        if len(kinds) < len(kind):
            out['nullable'] = True
        out['type'] = kinds[0] if kinds else 'string'
    if 'required' in out and 'properties' in out:
        out['required'] = [r for r in out['required'] if r in out['properties']]
    return out


#: A 400 that blames ONE declared tool: `… at 'tools[0].function_declarations[N]…'`.
_REJECTED = re.compile(r'function_declarations\[(\d+)\]')
_UNKNOWN = re.compile(r'Unknown name \\?"([^"\\]+)\\?"')


def _rejected_tool(text):
    """`(index, field)` when Gemini's 400 names one declaration, else None."""
    m = _REJECTED.search(text or '')
    if not m:
        return None
    field = _UNKNOWN.search(text or '')
    return int(m.group(1)), (field.group(1) if field else text[:80])


def _counts(usage):
    """`(uncached input, cache read, output)`. Gemini's prompt count includes the cached part,
    which the result types keep apart (None when it reported none), and its candidates count
    leaves out the thinking, which it bills as output."""
    cached = usage.get('cachedContentTokenCount')
    return (
        max(usage.get('promptTokenCount', 0) - (cached or 0), 0),
        cached,
        usage.get('candidatesTokenCount', 0) + usage.get('thoughtsTokenCount', 0),
    )


def _complete_google(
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
    # `effort` is accepted and NOT rendered: no Google key on any box here to prove the
    # field name, and a wrong one 400s every Gemini call — D9's exact shape. A recorded gap.
    payload = {
        'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
        'generationConfig': {'maxOutputTokens': max_tokens},
    }
    if json_schema:
        payload['generationConfig']['responseMimeType'] = 'application/json'
        payload['generationConfig']['responseSchema'] = _google_schema(json_schema)
    if system:
        payload['systemInstruction'] = {'parts': [{'text': system}]}
    resp = _post(
        _base_url('google', base_url) + f'/v1beta/models/{model}:generateContent',
        {'x-goog-api-key': api_key},
        payload,
        timeout,
        transport,
    )
    if resp.status_code != 200:
        raise _refuse_http('google', resp)
    body = resp.json()
    candidates = body.get('candidates') or []
    if not candidates:
        # Google reports safety blocks and empty answers here, not as HTTP errors.
        feedback = json.dumps(body.get('promptFeedback', {}))[:200]
        raise VendorRefused('google', f'Google returned no candidates ({feedback}) — retry.')
    parts = (candidates[0].get('content') or {}).get('parts') or []
    usage = body.get('usageMetadata', {})
    fresh, cached, written = _counts(usage)
    return CompletionResult(
        ''.join(p.get('text', '') for p in parts),
        model,
        fresh,
        written,
        candidates[0].get('finishReason') or '',
        cache_read=cached,
    )


def _to_google_contents(messages):
    contents = []
    for m in messages:
        content = m['content']
        role = 'model' if m['role'] == 'assistant' else 'user'
        if isinstance(content, str):
            contents.append({'role': role, 'parts': [{'text': content}]})
            continue
        parts = []
        for b in content:
            kind = b.get('type')
            if kind == 'text':
                parts.append({'text': b['text']})
            elif kind == 'image':
                parts.append(
                    {
                        'inlineData': {
                            'mimeType': b['source']['media_type'],
                            'data': b['source']['data'],
                        }
                    }
                )
            elif kind == 'tool_use':
                part = {'functionCall': {'name': b['name'], 'args': b.get('input') or {}}}
                if b.get('_thought_signature'):
                    part['thoughtSignature'] = b['_thought_signature']
                parts.append(part)
            elif kind == 'tool_result':
                # google matches by NAME, not id — the caller's ids carry 'name::id'
                # when they came from us (see _round_google), else the raw name.
                name = str(b['tool_use_id']).split('::', 1)[0]
                parts.append(
                    {
                        'functionResponse': {
                            'name': name,
                            'response': {'content': b.get('content') or ''},
                        }
                    }
                )
        contents.append({'role': role, 'parts': parts})
    return contents


def _round_google(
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
    # `effort` is accepted and NOT rendered: no Google key on any box here to prove the
    # field name, and a wrong one 400s every Gemini call — D9's exact shape. A recorded gap.
    payload = {
        'contents': _to_google_contents(messages),
        'generationConfig': {'maxOutputTokens': max_tokens},
    }
    if system:
        payload['systemInstruction'] = {'parts': [{'text': system}]}
    offered, withdrawn = list(tools), []
    while True:
        if offered:
            # Omitted outright when empty: `tools: [{functionDeclarations: []}]` is a
            # 400 here, and a round with every family withdrawn is a plain completion.
            payload['tools'] = [
                {
                    'functionDeclarations': [
                        {
                            'name': t['name'],
                            'description': t.get('description', ''),
                            'parameters': _google_schema(t['input_schema']),
                        }
                        for t in offered
                    ]
                }
            ]
        else:
            payload.pop('tools', None)
        resp = _post(
            _base_url('google', base_url) + f'/v1beta/models/{model}:generateContent',
            {'x-goog-api-key': api_key},
            payload,
            timeout,
            transport,
        )
        if resp.status_code == 200:
            break
        # ONE tool's schema refused is ONE tool withdrawn, never the step (R337's rule,
        # applied to the tool family): drop the declaration the 400 names and retry the
        # round; any other failure — or the retry failing for another reason — refuses.
        hit = _rejected_tool(resp.text) if resp.status_code == 400 else None
        if hit is None or hit[0] >= len(offered):
            raise _refuse_http('google', resp)
        index, field = hit
        withdrawn.append((offered[index]['name'], f'Gemini rejected its schema: {field}'))
        del offered[index]
    body = resp.json()
    candidates = body.get('candidates') or []
    if not candidates:
        feedback = json.dumps(body.get('promptFeedback', {}))[:200]
        raise VendorRefused('google', f'Google returned no candidates ({feedback}) — retry.')
    parts = (candidates[0].get('content') or {}).get('parts') or []
    text = ''.join(p.get('text', '') for p in parts if 'text' in p)
    calls = []
    for i, p in enumerate(parts):
        fc = p.get('functionCall')
        if fc:
            # google has no call ids; mint 'name::N' so tool_results_message round-trips.
            call = {'id': f'{fc["name"]}::{i}', 'name': fc['name'], 'input': fc.get('args') or {}}
            # Gemini 3.x REQUIRES the model's thoughtSignature echoed back on the
            # functionCall part next round (400 without it — a real-run lesson,
            # 2026-09-05, not in the wire tests' imagination). Carried on the
            # canonical block under a private key; only google reads it back.
            if p.get('thoughtSignature'):
                call['_thought_signature'] = p['thoughtSignature']
            calls.append(call)
    usage = body.get('usageMetadata', {})
    fresh, cached, written = _counts(usage)
    finish = candidates[0].get('finishReason') or ''
    return RoundResult(
        text,
        calls,
        'tool_use' if calls else (finish or 'end_turn'),
        model,
        fresh,
        written,
        withdrawn=withdrawn,
        cache_read=cached,
    )
