"""Wire-shape proof for the owned tool loop — the hermetic half of R1.

A full two-round conversation is driven against each vendor through
httpx.MockTransport: round one returns a tool call, the caller executes it and
appends the canonical transcript entries, round two's REQUEST is then asserted
byte-for-byte against what that vendor's API documents for tool results. That
round-trip is the part a single-shot test cannot see and where each vendor's shape
diverges hardest (openai's role:'tool' ordering; google matching responses by NAME
with no ids). What this suite cannot prove is that the vendors accept these shapes
today — the real tool-round runs recorded alongside (R272) are that proof.
"""

import json
import unittest

import httpx

from llm_core import vendor_tools as vt

TOOLS = [
    {
        'name': 'read_file',
        'description': 'Read a file.',
        'input_schema': {
            'type': 'object',
            'properties': {'path': {'type': 'string'}},
            'required': ['path'],
        },
    }
]


def _transport(replies, capture):
    replies = list(replies)

    def handler(request):
        capture.append(request)
        return httpx.Response(200, json=replies.pop(0))

    return httpx.MockTransport(handler)


def _drive_two_rounds(provider, model, replies):
    """Round 1 → execute the tool → round 2. Returns (requests, r1, r2)."""
    seen = []
    transport = _transport(replies, seen)
    messages = [{'role': 'user', 'content': 'what is in app.py?'}]
    r1 = vt.tool_round(provider, model, 'k', messages, TOOLS, system='s', transport=transport)
    messages.append(vt.assistant_blocks(r1))
    messages.append(vt.tool_results_message([(r1.tool_calls[0]['id'], 'print("hello")')]))
    r2 = vt.tool_round(provider, model, 'k', messages, TOOLS, system='s', transport=transport)
    return seen, r1, r2


_ANT_R1 = {
    'model': 'claude-x',
    'content': [
        {'type': 'text', 'text': 'Let me look.'},
        {'type': 'tool_use', 'id': 'tu_1', 'name': 'read_file', 'input': {'path': 'app.py'}},
    ],
    'stop_reason': 'tool_use',
    'usage': {'input_tokens': 1, 'output_tokens': 2},
}
_ANT_R2 = {
    'model': 'claude-x',
    'content': [{'type': 'text', 'text': 'It prints hello.'}],
    'stop_reason': 'end_turn',
    'usage': {'input_tokens': 3, 'output_tokens': 4},
}

_OAI_R1 = {
    'model': 'gpt-x',
    'choices': [
        {
            'message': {
                'role': 'assistant',
                'content': None,
                'tool_calls': [
                    {
                        'id': 'call_1',
                        'type': 'function',
                        'function': {'name': 'read_file', 'arguments': '{"path": "app.py"}'},
                    }
                ],
            },
            'finish_reason': 'tool_calls',
        }
    ],
    'usage': {'prompt_tokens': 1, 'completion_tokens': 2},
}
_OAI_R2 = {
    'model': 'gpt-x',
    'choices': [
        {'message': {'role': 'assistant', 'content': 'It prints hello.'}, 'finish_reason': 'stop'}
    ],
    'usage': {'prompt_tokens': 3, 'completion_tokens': 4},
}

_GOO_R1 = {
    'candidates': [
        {
            'content': {
                'parts': [{'functionCall': {'name': 'read_file', 'args': {'path': 'app.py'}}}]
            },
            'finishReason': 'STOP',
        }
    ],
    'usageMetadata': {'promptTokenCount': 1, 'candidatesTokenCount': 2},
}
_GOO_R2 = {
    'candidates': [{'content': {'parts': [{'text': 'It prints hello.'}]}, 'finishReason': 'STOP'}],
    'usageMetadata': {'promptTokenCount': 3, 'candidatesTokenCount': 4},
}


class AnthropicRoundTrip(unittest.TestCase):
    def test_two_rounds(self):
        seen, r1, r2 = _drive_two_rounds('anthropic', 'claude-x', [_ANT_R1, _ANT_R2])
        self.assertEqual(r1.stop_reason, 'tool_use')
        self.assertEqual(
            r1.tool_calls, [{'id': 'tu_1', 'name': 'read_file', 'input': {'path': 'app.py'}}]
        )
        body = json.loads(seen[1].content)
        self.assertEqual(
            [{k: v for k, v in t.items() if k != 'cache_control'} for t in body['tools']], TOOLS
        )
        # canonical transcript IS the wire transcript
        self.assertEqual(body['messages'][1]['content'][1]['type'], 'tool_use')
        self.assertEqual(body['messages'][2]['content'][0]['type'], 'tool_result')
        self.assertEqual(body['messages'][2]['content'][0]['tool_use_id'], 'tu_1')
        self.assertEqual(r2.text, 'It prints hello.')
        self.assertEqual(r2.stop_reason, 'end_turn')

    def test_private_carrier_keys_are_stripped_before_the_wire(self):
        """The canonical transcript carries `_`-prefixed keys that belong to US, not to a
        vendor — google's `_thought_signature` is the live one. Anthropic 400s on an
        unknown block key, so the strip is load-bearing and is pinned here rather than
        inferred from a transcript that happens not to contain one."""
        seen = []
        messages = [
            {
                'role': 'assistant',
                'content': [
                    {
                        'type': 'tool_use',
                        'id': 'tu_1',
                        'name': 'read_file',
                        'input': {'path': 'app.py'},
                        '_thought_signature': 'sig',
                    }
                ],
            }
        ]
        vt.tool_round(
            'anthropic', 'claude-x', 'k', messages, TOOLS, transport=_transport([_ANT_R2], seen)
        )
        self.assertNotIn('_thought_signature', seen[0].content.decode())


class OpenAIRoundTrip(unittest.TestCase):
    def test_two_rounds(self):
        seen, r1, r2 = _drive_two_rounds('openai', 'gpt-x', [_OAI_R1, _OAI_R2])
        self.assertEqual(r1.stop_reason, 'tool_use')
        self.assertEqual(r1.tool_calls[0]['input'], {'path': 'app.py'})
        body = json.loads(seen[1].content)
        self.assertEqual(body['reasoning_effort'], 'none')  # the real-run 400 lesson
        self.assertEqual(body['tools'][0]['function']['name'], 'read_file')
        self.assertEqual(body['tools'][0]['function']['parameters'], TOOLS[0]['input_schema'])
        roles = [m['role'] for m in body['messages']]
        # system, user, assistant(tool_calls), tool — the ordering openai REQUIRES:
        # the tool message directly follows the assistant message that called it.
        self.assertEqual(roles, ['system', 'user', 'assistant', 'tool'])
        self.assertEqual(body['messages'][2]['tool_calls'][0]['id'], 'call_1')
        self.assertEqual(
            json.loads(body['messages'][2]['tool_calls'][0]['function']['arguments']),
            {'path': 'app.py'},
        )
        self.assertEqual(body['messages'][3]['tool_call_id'], 'call_1')
        self.assertEqual(body['messages'][3]['content'], 'print("hello")')
        self.assertEqual(r2.text, 'It prints hello.')

    def test_unparseable_arguments_do_not_crash_the_round(self):
        reply = json.loads(json.dumps(_OAI_R1))
        reply['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = '{oops'
        seen = []
        r = vt.tool_round(
            'openai',
            'gpt-x',
            'k',
            [{'role': 'user', 'content': 'p'}],
            TOOLS,
            transport=_transport([reply], seen),
        )
        self.assertIn('_unparsed', r.tool_calls[0]['input'])


class GoogleRoundTrip(unittest.TestCase):
    def test_two_rounds(self):
        seen, r1, r2 = _drive_two_rounds('google', 'gemini-x', [_GOO_R1, _GOO_R2])
        self.assertEqual(r1.stop_reason, 'tool_use')
        # google has no call ids; ours are minted name::N and must round-trip to NAME
        self.assertEqual(r1.tool_calls[0]['id'], 'read_file::0')
        body = json.loads(seen[1].content)
        decls = body['tools'][0]['functionDeclarations']
        self.assertEqual(decls[0]['name'], 'read_file')
        self.assertEqual(decls[0]['parameters'], TOOLS[0]['input_schema'])
        parts_by_msg = [c['parts'] for c in body['contents']]
        self.assertIn('functionCall', parts_by_msg[1][0])
        fr = parts_by_msg[2][0]['functionResponse']
        self.assertEqual(fr['name'], 'read_file')
        self.assertEqual(fr['response']['content'], 'print("hello")')
        self.assertEqual(r2.text, 'It prints hello.')


_GEMINI_FIELDS = {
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
}


def _keys(schema, out=None):
    """Every key used anywhere in a schema tree (property NAMES excluded)."""
    out = set() if out is None else out
    if isinstance(schema, dict):
        for k, v in schema.items():
            out.add(k)
            if k == 'properties' and isinstance(v, dict):
                for prop in v.values():
                    _keys(prop, out)
            else:
                _keys(v, out)
    elif isinstance(schema, list):
        for v in schema:
            _keys(v, out)
    return out


class GoogleHearsOnlyItsSubset(unittest.TestCase):
    """D6: an MCP server's schema reaches the wire verbatim on every vendor but this one.
    Three live sourced steps on Gemini died on `$schema`, `$defs`/`$ref`,
    `type: ['array','null']` and `exclusiveMinimum` before the model saw a tool
    (2026-09-12, runs 20/28/30/31): a denylist loses to the next server's next key, so
    the narrowing is an ALLOWLIST of the fields Gemini's Schema declares, applied to every
    tool's `parameters` and to `responseSchema` alike. Catalog tools carry only allowed
    keys and are unchanged."""

    # bughunter's hostile server (scratchpad/hostile_server.py) plus a nested model
    HOSTILE = {
        'name': 'sentry__hostile',
        'description': 'Search with a schema the strict vendors reject.',
        'input_schema': {
            '$schema': 'http://json-schema.org/draft-07/schema#',
            'title': 'hostileArguments',
            'type': 'object',
            'additionalProperties': False,
            '$defs': {
                'Item': {
                    'type': 'object',
                    'properties': {
                        'n': {'type': 'integer', 'exclusiveMinimum': 0},
                        'kids': {'type': 'array', 'items': {'$ref': '#/$defs/Item'}},
                    },
                    'required': ['n', 'kids'],
                }
            },
            'properties': {
                'query': {'type': 'string', 'title': 'Query', 'examples': ['timeout']},
                'limit': {
                    'anyOf': [{'type': 'integer', 'minimum': 1}, {'type': 'null'}],
                    'default': 10,
                },
                'tags': {'type': ['array', 'null'], 'items': {'type': 'string'}},
                'id': {'type': 'string', 'format': 'uuid'},
                'p': {'type': 'string', 'pattern': '^a+$'},
                'c': {'const': 'fixed'},
                'labels': {'type': 'object', 'additionalProperties': {'type': 'string'}},
                'item': {'$ref': '#/$defs/Item'},
            },
            'required': ['query', 'c'],
        },
    }

    def _declared(self, tools, replies=(_GOO_R2,)):
        seen = []
        result = vt.tool_round(
            'google',
            'gemini-x',
            'k',
            [{'role': 'user', 'content': 'q'}],
            tools,
            transport=_transport(list(replies), seen),
        )
        bodies = [json.loads(r.content) for r in seen]
        return bodies, result

    def _hostile_params(self):
        bodies, _ = self._declared([*TOOLS, self.HOSTILE])
        decls = bodies[0]['tools'][0]['functionDeclarations']
        return decls, next(d for d in decls if d['name'] == 'sentry__hostile')['parameters']

    def test_only_allowlisted_fields_reach_the_wire_anywhere_in_the_tree(self):
        _decls, hostile = self._hostile_params()
        self.assertEqual(_keys(hostile) - _GEMINI_FIELDS, set(), json.dumps(hostile))

    def test_the_shape_constraint_and_the_catalog_tool_survive(self):
        decls, hostile = self._hostile_params()
        self.assertEqual(hostile['required'], ['query', 'c'])
        self.assertEqual(hostile['properties']['query'], {'type': 'string'})
        self.assertEqual(hostile['properties']['c'], {'enum': ['fixed']}, 'const becomes enum')
        catalog = next(d for d in decls if d['name'] == 'read_file')['parameters']
        self.assertEqual(catalog, TOOLS[0]['input_schema'], 'a catalog tool is untouched')

    def test_a_null_alternative_collapses_to_nullable(self):
        _decls, hostile = self._hostile_params()
        self.assertEqual(
            hostile['properties']['limit'], {'type': 'integer', 'minimum': 1, 'nullable': True}
        )
        self.assertEqual(
            hostile['properties']['tags'],
            {'type': 'array', 'items': {'type': 'string'}, 'nullable': True},
        )

    def test_a_ref_is_inlined_and_a_cycle_drops_the_property_with_a_note(self):
        _decls, hostile = self._hostile_params()
        item = hostile['properties']['item']
        self.assertEqual(item['properties']['n'], {'type': 'integer'}, '$ref inlined from $defs')
        self.assertNotIn('kids', item['properties'], 'the self-reference is a hole, not a 400')
        self.assertIn('omitted: kids', item['description'])
        self.assertEqual(item['required'], ['n'], 'a dropped property is not required either')

    def test_one_refused_declaration_is_withdrawn_and_the_round_retried(self):
        """R337's rule for the tool family: a 400 naming `function_declarations[N]` costs
        the step that ONE tool, reported by name — never the whole step."""
        seen = []
        refusal = httpx.Response(
            400,
            json={
                'error': {
                    'code': 400,
                    'message': 'Invalid JSON payload received. Unknown name "$schema" at '
                    "'tools[0].function_declarations[1].parameters': Cannot find field.",
                }
            },
        )
        replies = [refusal, httpx.Response(200, json=_GOO_R2)]

        def handler(request):
            seen.append(request)
            return replies.pop(0)

        result = vt.tool_round(
            'google',
            'gemini-x',
            'k',
            [{'role': 'user', 'content': 'q'}],
            [*TOOLS, self.HOSTILE],
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(len(seen), 2, 'the round was retried once')
        retried = json.loads(seen[1].content)['tools'][0]['functionDeclarations']
        self.assertEqual([d['name'] for d in retried], ['read_file'])
        self.assertEqual(
            result.withdrawn, [('sentry__hostile', 'Gemini rejected its schema: $schema')]
        )

    def test_a_400_that_names_no_declaration_still_refuses(self):
        def handler(_request):
            return httpx.Response(400, json={'error': {'message': 'API key not valid'}})

        with self.assertRaises(vt._vc.VendorRefused):
            vt.tool_round(
                'google',
                'gemini-x',
                'k',
                [{'role': 'user', 'content': 'q'}],
                TOOLS,
                transport=httpx.MockTransport(handler),
            )


class AnEmptyOfferGoesOnNoWire(unittest.TestCase):
    """Both families withdrawn is a plain completion: `tools: []` is a 400 on openai
    ("[] is too short") and `functionDeclarations: []` on google, so the key is omitted
    rather than sent empty — the vendor's quirk, in the vendor's module."""

    def _body(self, provider, model, reply):
        seen = []
        vt.tool_round(
            provider,
            model,
            'k',
            [{'role': 'user', 'content': 'q'}],
            [],
            transport=_transport([reply], seen),
        )
        return json.loads(seen[0].content)

    def test_google_omits_the_tools_key(self):
        self.assertNotIn('tools', self._body('google', 'gemini-x', _GOO_R2))

    def test_openai_omits_the_tools_key(self):
        self.assertNotIn('tools', self._body('openai', 'gpt-x', _OAI_R2))


class Refusals(unittest.TestCase):
    def test_unknown_provider_and_missing_key_are_named(self):
        for provider, key in (('mistral', 'k'), ('openai', '')):
            with self.subTest(provider=provider, key=bool(key)):
                with self.assertRaises(vt._vc.VendorRefused) as ctx:
                    vt.tool_round(provider, 'm', key, [], TOOLS)
                self.assertTrue(str(ctx.exception).strip())


_IMG = {
    'type': 'image',
    'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'aGk='},
}


class ImageBlocks(unittest.TestCase):
    """User-message image blocks ride each wire's multimodal shape — real-run proven
    on both vendors 2026-09-05; these pin the translation those runs exercised."""

    def _first_request(self, provider, model, reply):
        seen = []
        vt.tool_round(
            provider,
            model,
            'k',
            [{'role': 'user', 'content': [_IMG, {'type': 'text', 'text': 'what color?'}]}],
            TOOLS,
            transport=_transport([reply], seen),
        )
        return json.loads(seen[0].content)

    def test_openai_images_ride_as_data_uri_parts(self):
        body = self._first_request('openai', 'gpt-x', _OAI_R2)
        user = [m for m in body['messages'] if m['role'] == 'user'][0]
        kinds = [p['type'] for p in user['content']]
        self.assertIn('image_url', kinds)
        img = [p for p in user['content'] if p['type'] == 'image_url'][0]
        self.assertEqual(img['image_url']['url'], 'data:image/png;base64,aGk=')
        self.assertIn('text', kinds)

    def test_google_images_ride_as_inline_data(self):
        body = self._first_request('google', 'gemini-x', _GOO_R2)
        parts = body['contents'][0]['parts']
        inline = [p for p in parts if 'inlineData' in p][0]
        self.assertEqual(inline['inlineData'], {'mimeType': 'image/png', 'data': 'aGk='})

    def test_anthropic_images_pass_through_canonically(self):
        body = self._first_request('anthropic', 'claude-x', _ANT_R2)
        self.assertEqual(body['messages'][0]['content'][0], _IMG)


if __name__ == '__main__':
    unittest.main()
