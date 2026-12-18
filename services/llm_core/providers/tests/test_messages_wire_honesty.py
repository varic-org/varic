"""A reply on the Messages wire is read for what it says — the Phase 0 half of the endpoint
plan (ledger D2 · D4 · D5 · D6).

Every case here was first met on a real server, not invented: a shim that emits a
`tool_use` block with no `id`; a reasoning model that spends the whole `max_tokens` on
thinking and writes nothing (`qwen3:8b` at 4096, measured); a hosted endpoint answering
400 to a forced `tool_choice` (DeepSeek, "Thinking mode does not support this tool_choice").
What the fixtures pin is that each of those now comes out as a NAMED `VendorRefused` that
fits through chat's error frame — never a `KeyError`, never a green empty answer, never the
word "endpoint" shown to a person.

Run: cd services && python3 -m unittest llm_core.providers.tests.test_messages_wire_honesty -v
"""

import os
import unittest
from unittest import mock

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.providers import resend
from llm_core.providers.base import VendorRefused
from llm_core.runtime import scrub

_LOCAL = 'http://127.0.0.1:8080'
TOOLS = [{'name': 'read_file', 'description': 'Read a file.', 'input_schema': {'type': 'object'}}]
SCHEMA = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}}


def setUpModule():
    # Resends here would wait the real backoff; what is resent is `test_resend`'s.
    unittest.enterModuleContext(mock.patch.object(resend, 'BACKOFF_S', (0, 0)))


def _server(status=200, json=None, text=None):
    def handler(request):
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=json)

    return httpx.MockTransport(handler)


def _round(transport, provider='endpoint', max_tokens=4096):
    return vt.tool_round(
        provider,
        'served',
        'k',
        [{'role': 'user', 'content': 'hi'}],
        TOOLS,
        system='s',
        max_tokens=max_tokens,
        transport=transport,
        base_url=_LOCAL,
    )


def _complete(transport, provider='endpoint', json_schema=None, max_tokens=4096):
    return vc.complete(
        provider,
        'served',
        'k',
        'hi',
        system='s',
        max_tokens=max_tokens,
        json_schema=json_schema,
        transport=transport,
        base_url=_LOCAL,
    )


class _Isolated(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('VARIC_ENDPOINT_BASE_URL', None)

    def assertSpeakable(self, exc):
        """The sentence survives chat's sanitizer verbatim — otherwise the user sees
        'AI service error (VendorRefused)', the mute failure R256 forbids."""
        self.assertEqual(scrub.sanitize_error(exc), str(exc), str(exc))
        self.assertNotIn('endpoint', str(exc))
        self.assertIn('your server', str(exc))


class AMalformedToolCall(_Isolated):
    """D4 — a `tool_use` block with no `id` or `name` used to raise `KeyError` inside the
    vendor module, which local chat and local agent do not catch."""

    def test_a_block_with_no_id_is_a_named_refusal_not_a_key_error(self):
        reply = {
            'content': [{'type': 'tool_use', 'name': 'read_file', 'input': {'path': 'a'}}],
            'stop_reason': 'tool_use',
            'usage': {},
        }
        with self.assertRaises(VendorRefused) as caught:
            _round(_server(json=reply))
        self.assertIn('missing its id', str(caught.exception))
        self.assertSpeakable(caught.exception)

    def test_a_block_with_neither_names_both(self):
        reply = {'content': [{'type': 'tool_use', 'function': {}}], 'usage': {}}
        with self.assertRaises(VendorRefused) as caught:
            _round(_server(json=reply))
        self.assertIn('missing its id and name', str(caught.exception))

    def test_a_200_that_is_not_json_is_a_named_refusal(self):
        with self.assertRaises(VendorRefused) as caught:
            _round(_server(text='<!DOCTYPE html><html><body>proxy</body></html>'))
        self.assertIn('not JSON', str(caught.exception))
        self.assertSpeakable(caught.exception)
        with self.assertRaises(VendorRefused):
            _complete(_server(text='<html>'))

    def test_a_well_formed_block_is_unchanged(self):
        reply = {
            'content': [{'type': 'tool_use', 'id': 't1', 'name': 'read_file', 'input': {}}],
            'stop_reason': 'tool_use',
            'usage': {},
        }
        self.assertEqual(_round(_server(json=reply)).tool_calls[0]['id'], 't1')


class ASpentBudget(_Isolated):
    """D2 — `stop_reason: max_tokens`, no text, no call: the model thought for the whole
    budget. Measured on qwen3:8b at 4096. Used to come back as a successful ''."""

    _ALL_THINKING = {
        'content': [{'type': 'thinking', 'thinking': 'let me consider...'}],
        'stop_reason': 'max_tokens',
        'usage': {'input_tokens': 10, 'output_tokens': 4096},
    }

    def test_a_round_that_only_thought_is_refused_with_the_budget_named(self):
        with self.assertRaises(VendorRefused) as caught:
            _round(_server(json=self._ALL_THINKING), max_tokens=4096)
        self.assertIn('(4096)', str(caught.exception))
        self.assertIn('wrote no answer', str(caught.exception))
        self.assertSpeakable(caught.exception)

    def test_a_completion_that_only_thought_is_refused_too(self):
        with self.assertRaises(VendorRefused):
            _complete(_server(json=self._ALL_THINKING))

    def test_a_schema_forced_completion_that_never_emitted_is_refused_not_retried(self):
        """The shaped path retries a shape miss; a spent budget is the same empty reply
        at twice the spend, so it is a refusal before the parse/retry contract sees it."""
        with self.assertRaises(VendorRefused):
            _complete(_server(json=self._ALL_THINKING), json_schema=SCHEMA)

    def test_max_tokens_with_text_is_still_the_text(self):
        """Cut-off prose is Phase 1's table (c8); Phase 0 only stops the EMPTY case lying."""
        reply = {
            'content': [{'type': 'text', 'text': 'partial answer'}],
            'stop_reason': 'max_tokens',
            'usage': {},
        }
        self.assertEqual(_round(_server(json=reply)).text, 'partial answer')
        self.assertEqual(_complete(_server(json=reply)).text, 'partial answer')

    def test_max_tokens_with_a_tool_call_is_still_the_call(self):
        reply = {
            'content': [{'type': 'tool_use', 'id': 't1', 'name': 'read_file', 'input': {}}],
            'stop_reason': 'max_tokens',
            'usage': {},
        }
        self.assertEqual(len(_round(_server(json=reply)).tool_calls), 1)

    def test_an_honest_end_turn_with_no_text_is_not_a_refusal_here(self):
        """`end_turn` + '' is Phase 1's "your model returned nothing" row; this slice
        refuses only what the server itself labelled a spent budget."""
        reply = {'content': [], 'stop_reason': 'end_turn', 'usage': {}}
        self.assertEqual(_round(_server(json=reply)).text, '')


class WhoIsNamed(_Isolated):
    """D5 — `_who` maps `endpoint` to 'your server' thirty lines above `_refuse_http`, which
    never called it. The hosted vendors' sentences are byte-identical to before."""

    def test_a_401_from_your_server_never_says_endpoint(self):
        with self.assertRaises(VendorRefused) as caught:
            _round(_server(401, json={'error': 'nope'}))
        self.assertIn('your server rejected the key', str(caught.exception))
        self.assertSpeakable(caught.exception)

    def test_a_429_and_a_500_from_your_server_never_say_endpoint(self):
        for status in (429, 500):
            with self.assertRaises(VendorRefused) as caught:
                _round(_server(status, json={'error': 'x'}))
            self.assertNotIn('endpoint', str(caught.exception))
            self.assertIn('your server', str(caught.exception))

    def test_a_hosted_vendor_keeps_its_exact_wording(self):
        with self.assertRaises(VendorRefused) as caught:
            vt.tool_round(
                'anthropic',
                'claude-x',
                'k',
                [{'role': 'user', 'content': 'hi'}],
                TOOLS,
                system='s',
                transport=_server(401, json={}),
            )
        self.assertEqual(
            str(caught.exception),
            'Anthropic rejected this credential (401) — '
            'reconnect the Anthropic key for this project and retry.',
        )


class AForcedShapeRefused(_Isolated):
    """D6 — a 400 on a schema-forced call is the SERVER rejecting `tool_choice` (DeepSeek:
    "Thinking mode does not support this tool_choice"). It must name the status and the
    shape, so nobody goes and changes a model that was never the problem."""

    def test_the_400_names_the_forced_shape_and_the_server(self):
        body = {'error': {'message': 'Thinking mode does not support this tool_choice'}}
        with self.assertRaises(VendorRefused) as caught:
            _complete(_server(400, json=body), json_schema=SCHEMA)
        msg = str(caught.exception)
        self.assertIn('answered 400 to the forced output shape', msg)
        self.assertIn('the server rejected it, not the model', msg)
        self.assertSpeakable(caught.exception)

    def test_a_400_on_a_plain_completion_is_the_generic_sentence(self):
        with self.assertRaises(VendorRefused) as caught:
            _complete(_server(400, json={'error': 'bad'}))
        self.assertNotIn('forced output shape', str(caught.exception))
        self.assertIn('your server answered 400', str(caught.exception))
        self.assertSpeakable(caught.exception)


class ANonTwoHundredNobodyHasASentenceFor(_Isolated):
    """The generic branch built its sentence out of the RESPONSE BODY, and a body is not
    ours to speak with. A proxy in front of a user's server answers 502 with a full HTML
    error page: 200 bytes of it went into the refusal, which put the sentence over the
    sanitizer's 200-char limit, so chat replaced the status code — the one fact worth
    having — with a guess about ACCESS and sent the person to Settings. Observed end to
    end, 2026-09-24.

    `credentials_core/validate` already settled this for the connect probe, in the same
    words: from a server we did not write, only the STATUS CODE and a fixed sentence may
    reach anything a person reads. This is that rule, applied at the wire."""

    PAGE = (
        '<!DOCTYPE html><html><head><title>502 Bad Gateway</title></head><body>'
        '<h1>Error 502</h1><p>The edge could not reach the origin. Ray ID: '
        '8f2c1d4e9a7b3c5d. Your request token was not forwarded.</p></body></html>'
    )

    def test_a_proxy_error_page_does_not_cost_the_person_the_status_code(self):
        with self.assertRaises(VendorRefused) as caught:
            _complete(_server(502, text=self.PAGE))
        self.assertIn('502', str(caught.exception))
        self.assertSpeakable(caught.exception)

    def test_nothing_the_server_wrote_is_repeated_back(self):
        with self.assertRaises(VendorRefused) as caught:
            _complete(_server(502, text=self.PAGE))
        self.assertNotIn('Ray ID', str(caught.exception))
        self.assertNotIn('Bad Gateway', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
