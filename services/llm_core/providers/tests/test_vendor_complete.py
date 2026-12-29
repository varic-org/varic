"""Wire-shape proof for the thin vendor completion — the hermetic half of R1.

Every request `vendor_complete` sends is asserted byte-for-byte against what the
vendor's HTTP API documents, via httpx.MockTransport — no network, no credential, no
spend. What this suite CANNOT prove, by design, is that the vendors accept these
shapes today: that is a real-run proof (docs/BUILDING_SMART_FEATURES.md R1 — this suite tests plumbing,
and only a real model run may be quoted as the feature working).
"""

import json
import os
import unittest
from unittest import mock

import httpx

from llm_core import vendor_complete as vc
from llm_core.providers import resend


def setUpModule():
    # Resends here would wait the real backoff; what is resent is `test_resend`'s.
    unittest.enterModuleContext(mock.patch.object(resend, 'BACKOFF_S', (0, 0)))


def _transport(reply, status=200, capture=None):
    def handler(request):
        if capture is not None:
            capture.append(request)
        return httpx.Response(status, json=reply)

    return httpx.MockTransport(handler)


_ANTHROPIC_REPLY = {
    'model': 'claude-x',
    'content': [{'type': 'text', 'text': 'ant-answer'}],
    'usage': {'input_tokens': 3, 'output_tokens': 5},
    'stop_reason': 'end_turn',
}
_OPENAI_REPLY = {
    'model': 'gpt-x',
    'choices': [
        {'message': {'role': 'assistant', 'content': 'oai-answer'}, 'finish_reason': 'stop'}
    ],
    'usage': {'prompt_tokens': 7, 'completion_tokens': 11},
}
_GOOGLE_REPLY = {
    'candidates': [{'content': {'parts': [{'text': 'goo-answer'}]}, 'finishReason': 'STOP'}],
    'usageMetadata': {'promptTokenCount': 13, 'candidatesTokenCount': 17},
}


class WireShapes(unittest.TestCase):
    def test_anthropic_request_and_result(self):
        seen = []
        r = vc.complete(
            'anthropic',
            'claude-x',
            'k',
            'p',
            system='s',
            transport=_transport(_ANTHROPIC_REPLY, capture=seen),
        )
        req = seen[0]
        self.assertEqual(str(req.url), 'https://api.anthropic.com/v1/messages')
        self.assertEqual(req.headers['x-api-key'], 'k')
        self.assertEqual(req.headers['anthropic-version'], '2023-06-01')
        body = json.loads(req.content)
        self.assertEqual(body['messages'], [{'role': 'user', 'content': 'p'}])
        self.assertEqual(
            body['system'], [{'type': 'text', 'text': 's', 'cache_control': {'type': 'ephemeral'}}]
        )
        # one call, one reply: no automatic breakpoint on a tail nothing will read back
        self.assertNotIn('cache_control', body)
        self.assertNotIn('tools', body)
        self.assertEqual(
            (r.text, r.input_tokens, r.output_tokens, r.stop_reason),
            ('ant-answer', 3, 5, 'end_turn'),
        )

    def test_the_cache_counts_ride_on_the_completion(self):
        reply = {
            **_ANTHROPIC_REPLY,
            'usage': {
                'input_tokens': 50,
                'output_tokens': 5,
                'cache_read_input_tokens': 3000,
                'cache_creation_input_tokens': 700,
            },
        }
        r = vc.complete('anthropic', 'claude-x', 'k', 'p', transport=_transport(reply))
        self.assertEqual((r.input_tokens, r.cache_read, r.cache_write), (50, 3000, 700))
        r = vc.complete('openai', 'gpt-x', 'k', 'p', transport=_transport(_OPENAI_REPLY))
        self.assertIsNone(r.cache_read)
        self.assertIsNone(r.cache_write)

    def test_openai_request_and_result(self):
        seen = []
        r = vc.complete(
            'openai',
            'gpt-x',
            'k',
            'p',
            system='s',
            transport=_transport(_OPENAI_REPLY, capture=seen),
        )
        req = seen[0]
        self.assertEqual(str(req.url), 'https://api.openai.com/v1/chat/completions')
        self.assertEqual(req.headers['authorization'], 'Bearer k')
        body = json.loads(req.content)
        self.assertEqual(body['messages'][0], {'role': 'system', 'content': 's'})
        self.assertEqual(body['messages'][1], {'role': 'user', 'content': 'p'})
        self.assertIn('max_completion_tokens', body)
        self.assertEqual((r.text, r.input_tokens, r.output_tokens), ('oai-answer', 7, 11))

    def test_google_request_and_result(self):
        seen = []
        r = vc.complete(
            'google',
            'gemini-x',
            'k',
            'p',
            system='s',
            transport=_transport(_GOOGLE_REPLY, capture=seen),
        )
        req = seen[0]
        self.assertEqual(
            str(req.url),
            'https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent',
        )
        self.assertEqual(req.headers['x-goog-api-key'], 'k')
        body = json.loads(req.content)
        self.assertEqual(body['contents'][0]['parts'], [{'text': 'p'}])
        self.assertEqual(body['systemInstruction'], {'parts': [{'text': 's'}]})
        self.assertEqual((r.text, r.input_tokens, r.output_tokens), ('goo-answer', 13, 17))


class Refusals(unittest.TestCase):
    """Every failure is a VendorRefused whose sentence a user could act on (R6)."""

    def test_unknown_provider_is_refused_by_name(self):
        with self.assertRaises(vc.VendorRefused) as ctx:
            vc.complete('mistral', 'm', 'k', 'p')
        self.assertIn('mistral', str(ctx.exception))

    def test_missing_credential_is_refused_with_an_action(self):
        with self.assertRaises(vc.VendorRefused) as ctx:
            vc.complete('openai', 'gpt-x', '', 'p')
        self.assertIn('connect', str(ctx.exception).lower())

    def test_bad_credential_names_the_provider_and_the_fix(self):
        for provider, model, name in (
            ('anthropic', 'c', 'Anthropic'),
            ('openai', 'g', 'OpenAI'),
            ('google', 'gm', 'Google'),
        ):
            with self.subTest(provider=provider):
                with self.assertRaises(vc.VendorRefused) as ctx:
                    vc.complete(
                        provider, model, 'k', 'p', transport=_transport({'error': 'no'}, status=401)
                    )
                msg = str(ctx.exception)
                # The product's name for it, never the id.
                self.assertIn(f'{name} rejected this credential', msg)
                self.assertNotIn(provider, msg)
                self.assertIn('reconnect', msg.lower())

    def test_google_safety_block_is_a_refusal_not_an_empty_answer(self):
        with self.assertRaises(vc.VendorRefused):
            vc.complete(
                'google',
                'gm',
                'k',
                'p',
                transport=_transport({'promptFeedback': {'blockReason': 'SAFETY'}}),
            )

    def test_every_refusal_has_a_nonempty_reason(self):
        cases = [
            lambda: vc.complete('nope', 'm', 'k', 'p'),
            lambda: vc.complete('openai', 'm', '', 'p'),
            lambda: vc.complete('openai', 'm', 'k', 'p', transport=_transport({}, status=500)),
        ]
        for i, case in enumerate(cases):
            with self.subTest(case=i):
                with self.assertRaises(vc.VendorRefused) as ctx:
                    case()
                self.assertTrue(str(ctx.exception).strip())


class NoSwitch(unittest.TestCase):
    """Every registered vendor but Anthropic is served; nothing turns one on."""

    def test_every_registered_vendor_but_anthropic_is_served_with_no_switch(self):
        # A vendor added to REGISTRY is served the moment it lands: no env var lights it.
        self.assertEqual(vc.HTTP_VENDORS, vc.PROVIDERS - {'anthropic'})

    def test_base_urls_are_env_overridable(self):
        with mock.patch.dict(os.environ, {'VARIC_OPENAI_BASE_URL': 'http://127.0.0.1:1/'}):
            seen = []
            vc.complete('openai', 'g', 'k', 'p', transport=_transport(_OPENAI_REPLY, capture=seen))
            self.assertTrue(str(seen[0].url).startswith('http://127.0.0.1:1/'))


_SCHEMA = {
    'type': 'object',
    'properties': {'ok': {'type': 'boolean'}},
    'required': ['ok'],
    'additionalProperties': False,
}


class ShapedOutput(unittest.TestCase):
    """The json_schema leg, per vendor — real-run proven on both vendors 2026-09-05
    (and on anthropic's forced-tool idiom hermetically; its real run rides the lit
    cloud shaped path). Pins include google's OpenAPI-subset sanitisation, learned
    from a real 400."""

    def test_openai_sends_strict_response_format(self):
        seen = []
        vc.complete(
            'openai',
            'g',
            'k',
            'p',
            json_schema=_SCHEMA,
            transport=_transport(_OPENAI_REPLY, capture=seen),
        )
        body = json.loads(seen[0].content)
        rf = body['response_format']
        self.assertEqual(rf['type'], 'json_schema')
        self.assertTrue(rf['json_schema']['strict'])
        self.assertEqual(rf['json_schema']['schema'], _SCHEMA)

    def test_google_sends_sanitised_response_schema(self):
        seen = []
        vc.complete(
            'google',
            'gm',
            'k',
            'p',
            json_schema=_SCHEMA,
            transport=_transport(_GOOGLE_REPLY, capture=seen),
        )
        body = json.loads(seen[0].content)
        cfg = body['generationConfig']
        self.assertEqual(cfg['responseMimeType'], 'application/json')
        self.assertNotIn('additionalProperties', json.dumps(cfg['responseSchema']))
        self.assertEqual(cfg['responseSchema']['properties'], _SCHEMA['properties'])

    def test_anthropic_asks_for_its_own_json_format_and_never_forces_a_tool(self):
        reply = {
            'model': 'c',
            'content': [
                {'type': 'thinking', 'thinking': '', 'signature': 's'},
                {'type': 'text', 'text': '{"ok": true}'},
            ],
            'usage': {'input_tokens': 1, 'output_tokens': 1},
            'stop_reason': 'end_turn',
        }
        seen = []
        r = vc.complete(
            'anthropic',
            'claude-opus-5-6',
            'k',
            'p',
            json_schema={'type': 'object', 'properties': {'ok': {'type': 'boolean'}}},
            effort='low',
            transport=_transport(reply, capture=seen),
        )
        body = json.loads(seen[0].content)
        self.assertNotIn('tool_choice', body)
        self.assertNotIn('tools', body)
        self.assertEqual(body['output_config']['effort'], 'low')
        self.assertEqual(
            body['output_config']['format'],
            {
                'type': 'json_schema',
                'schema': {
                    'type': 'object',
                    'properties': {'ok': {'type': 'boolean'}},
                    'additionalProperties': False,
                },
            },
        )
        self.assertEqual(json.loads(r.text), {'ok': True})

    def test_google_keeps_cached_input_apart_and_counts_thinking_as_output(self):
        usage = {
            'promptTokenCount': 100,
            'cachedContentTokenCount': 60,
            'candidatesTokenCount': 5,
            'thoughtsTokenCount': 30,
        }
        r = vc.complete(
            'google',
            'gm',
            'k',
            'p',
            transport=_transport({**_GOOGLE_REPLY, 'usageMetadata': usage}),
        )
        self.assertEqual((r.input_tokens, r.cache_read, r.output_tokens), (40, 60, 35))

    def test_the_other_vendors_wires_carry_no_marker(self):
        for provider, model, reply in (
            ('openai', 'gpt-x', _OPENAI_REPLY),
            ('google', 'gemini-x', _GOOGLE_REPLY),
        ):
            with self.subTest(provider=provider):
                seen = []
                vc.complete(
                    provider,
                    model,
                    'k',
                    'p',
                    system='s',
                    json_schema=_SCHEMA,
                    transport=_transport(reply, capture=seen),
                )
                self.assertNotIn('cache_control', seen[0].content.decode())


if __name__ == '__main__':
    unittest.main()
