"""Wire-shape proof for `endpoint` — a server the USER runs, over the Messages API.

Same discipline as test_vendor_complete: httpx.MockTransport, no network, no credential,
no spend. What it pins is the half that is this vendor's own — WHERE the call goes (a
per-project base URL, never a fixed table) and HOW it authenticates (both header
spellings, because the servers do not agree on which one they read) — plus the refusal a
project with no server connected must get. The request BODY is the shared Messages wire
and is pinned by test_vendor_complete / test_prompt_cache; duplicating it here would just
give the two copies somewhere to disagree.

What this suite cannot prove, as ever (docs/BUILDING_SMART_FEATURES.md R1), is that a
real vLLM / llama-server / LiteLLM accepts these bytes today. That is the recorded
real-run proof `endpoint` owes before it joins `enabled_providers()`.
"""

import json
import os
import unittest
from unittest import mock

import httpx

from llm_core import vendor_complete as vc
from llm_core import vendor_tools as vt
from llm_core.providers import endpoint

TOOLS = [
    {
        'name': 'read_file',
        'description': 'Read a file.',
        'input_schema': {'type': 'object', 'properties': {'path': {'type': 'string'}}},
    }
]

_REPLY = {
    'model': 'served-model',
    'content': [{'type': 'text', 'text': 'local-answer'}],
    'usage': {'input_tokens': 2, 'output_tokens': 3},
    'stop_reason': 'end_turn',
}
_TOOL_REPLY = {
    'model': 'served-model',
    'content': [{'type': 'tool_use', 'id': 'tu_1', 'name': 'read_file', 'input': {'path': 'a.py'}}],
    'usage': {'input_tokens': 1, 'output_tokens': 2},
    'stop_reason': 'tool_use',
}

_LOCAL = 'http://127.0.0.1:8080'


def _transport(reply, capture):
    def handler(request):
        capture.append(request)
        return httpx.Response(200, json=reply)

    return httpx.MockTransport(handler)


class _NoAmbientUrl(unittest.TestCase):
    """The env var is the fallback under test — a developer's own export must not decide
    what these assertions see."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('VARIC_ENDPOINT_BASE_URL', None)


class YourServerWire(_NoAmbientUrl):
    def test_a_completion_goes_to_the_per_call_server(self):
        seen = []
        r = vc.complete(
            'endpoint',
            'served-model',
            'k',
            'p',
            system='s',
            base_url=_LOCAL,
            transport=_transport(_REPLY, seen),
        )
        req = seen[0]
        self.assertEqual(str(req.url), f'{_LOCAL}/v1/messages')
        self.assertEqual(req.headers['anthropic-version'], '2023-06-01')
        body = json.loads(req.content)
        self.assertEqual(body['messages'], [{'role': 'user', 'content': 'p'}])
        self.assertEqual(body['model'], 'served-model')
        self.assertEqual((r.text, r.input_tokens, r.output_tokens), ('local-answer', 2, 3))

    def test_a_pasted_address_with_whitespace_still_dials_correctly(self):
        """THE PROBE AND THE WIRE MUST NORMALISE THE SAME STORED STRING.

        This host is typed by a person and kept. `credentials_core` strips before it probes,
        so ' http://127.0.0.1:8080' tested GREEN while every real call built
        ' http://127.0.0.1:8080/v1/messages' and died in httpx. A connection that passes its
        own test and cannot run is the worst shape this feature has, because the product
        told the user it had checked."""
        seen = []
        vc.complete(
            'endpoint',
            'served-model',
            'k',
            'p',
            base_url=f'  {_LOCAL}  ',
            transport=_transport(_REPLY, seen),
        )
        self.assertEqual(str(seen[0].url), f'{_LOCAL}/v1/messages')

    def test_a_tool_round_goes_to_the_same_server(self):
        seen = []
        r = vt.tool_round(
            'endpoint',
            'served-model',
            'k',
            [{'role': 'user', 'content': 'what is in a.py?'}],
            TOOLS,
            system='s',
            base_url=_LOCAL,
            transport=_transport(_TOOL_REPLY, seen),
        )
        self.assertEqual(str(seen[0].url), f'{_LOCAL}/v1/messages')
        self.assertEqual(seen[0].headers['anthropic-version'], '2023-06-01')
        body = json.loads(seen[0].content)
        self.assertEqual([t['name'] for t in body['tools']], ['read_file'])
        self.assertEqual(r.stop_reason, 'tool_use')
        self.assertEqual(
            r.tool_calls, [{'id': 'tu_1', 'name': 'read_file', 'input': {'path': 'a.py'}}]
        )

    def test_a_key_is_sent_under_both_spellings(self):
        """The servers disagree about which header carries the key and each ignores the
        one it does not know, so both go out or a whole family of servers 401s."""
        seen = []
        vc.complete(
            'endpoint', 'm', 'secret', 'p', base_url=_LOCAL, transport=_transport(_REPLY, seen)
        )
        self.assertEqual(seen[0].headers['x-api-key'], 'secret')
        self.assertEqual(seen[0].headers['authorization'], 'Bearer secret')

    def test_no_key_sends_neither_auth_header(self):
        """An empty credential is a 401 on some of these servers rather than the no-op it
        looks like — a llama-server started without --api-key wants no header at all."""
        for call in (
            lambda t: vc.complete('endpoint', 'm', '', 'p', base_url=_LOCAL, transport=t),
            lambda t: vt.tool_round(
                'endpoint',
                'm',
                '',
                [{'role': 'user', 'content': 'p'}],
                [],
                base_url=_LOCAL,
                transport=t,
            ),
        ):
            seen = []
            call(_transport(_REPLY, seen))
            self.assertNotIn('x-api-key', seen[0].headers)
            self.assertNotIn('authorization', seen[0].headers)
            self.assertEqual(seen[0].headers['anthropic-version'], '2023-06-01')

    def test_a_trailing_slash_on_the_url_is_not_doubled(self):
        seen = []
        vc.complete(
            'endpoint', 'm', 'k', 'p', base_url=f'{_LOCAL}/', transport=_transport(_REPLY, seen)
        )
        self.assertEqual(str(seen[0].url), f'{_LOCAL}/v1/messages')

    def test_a_fragment_or_a_query_on_the_stored_url_cannot_move_the_path(self):
        """The same stored string, normalised by the same function the probe uses
        (`credentials_core.urlguard.canonical`). Before that, `base + '/v1/messages'` on
        `http://host/#` was a URL httpx dials as `/` — so the call landed on the server's
        root while the connection had tested green."""
        for typed in (f'{_LOCAL}/#', f'{_LOCAL}/?x=1', f'{_LOCAL}/#/chat', f'  {_LOCAL}//  '):
            with self.subTest(typed=typed):
                seen = []
                vc.complete(
                    'endpoint', 'm', 'k', 'p', base_url=typed, transport=_transport(_REPLY, seen)
                )
                self.assertEqual(str(seen[0].url), f'{_LOCAL}/v1/messages')


class AServerThatIsNotThereSaysSo(_NoAmbientUrl):
    """THE COMMONEST FAILURE OF A BOX SOMEONE RUNS THEMSELVES — it is not running, the port
    moved, the laptop is on a different network — and it had no sentence at all: httpx's
    exception came out of the vendor call raw, which is the one thing `VendorRefused` exists
    to prevent. Every other vendor here answers from an address varic publishes."""

    def _raising(self, exc):
        def handler(request):
            raise exc

        return httpx.MockTransport(handler)

    def test_a_connection_failure_is_a_named_refusal_on_both_legs(self):
        for call in (
            lambda t: vc.complete('endpoint', 'm', 'k', 'p', base_url=_LOCAL, transport=t),
            lambda t: vt.tool_round(
                'endpoint',
                'm',
                'k',
                [{'role': 'user', 'content': 'p'}],
                TOOLS,
                base_url=_LOCAL,
                transport=t,
            ),
        ):
            with self.assertRaises(vc.VendorRefused) as caught:
                call(self._raising(httpx.ConnectError('connection refused')))
            message = str(caught.exception)
            self.assertEqual(caught.exception.provider, 'endpoint')
            self.assertIn('your server', message)
            self.assertIn('running and reachable', message)
            self.assertLess(len(message), 200)

    def test_the_refusal_names_the_exception_CLASS_and_never_its_message(self):
        """httpx reports several of these by quoting the request, and the request carries
        the key. Same discipline as `credentials_core/validate._unreachable`."""
        leak = "proxy refused b'Authorization: Bearer sk-do-not-print'"
        with self.assertRaises(vc.VendorRefused) as caught:
            vc.complete(
                'endpoint',
                'm',
                'sk-do-not-print',
                'p',
                base_url=_LOCAL,
                transport=self._raising(httpx.ConnectError(leak)),
            )
        self.assertIn('ConnectError', str(caught.exception))
        self.assertNotIn('sk-do-not-print', str(caught.exception))

    def test_a_timeout_is_named_too(self):
        with self.assertRaises(vc.VendorRefused) as caught:
            vc.complete(
                'endpoint',
                'm',
                'k',
                'p',
                base_url=_LOCAL,
                transport=self._raising(httpx.ReadTimeout('too slow')),
            )
        self.assertIn('ReadTimeout', str(caught.exception))

    def test_a_hosted_vendor_on_this_wire_is_named_as_itself(self):
        """`endpoint` is not a vendor — it is whichever server the project pointed at — so
        it is the one that reads "your server"; anthropic's refusal says Anthropic."""
        with self.assertRaises(vc.VendorRefused) as caught:
            vc.complete(
                'anthropic',
                'claude-x',
                'k',
                'p',
                transport=self._raising(httpx.ConnectError('down')),
            )
        self.assertIn('Anthropic', str(caught.exception))
        self.assertNotIn('your server', str(caught.exception))


class WhereTheUrlComesFrom(_NoAmbientUrl):
    """Per-call beats env beats default — and the default is empty on purpose."""

    def _url(self, base_url=None):
        seen = []
        vc.complete(
            'endpoint', 'm', 'k', 'p', base_url=base_url, transport=_transport(_REPLY, seen)
        )
        return str(seen[0].url)

    def test_the_per_call_url_beats_the_env_var(self):
        with mock.patch.dict(os.environ, {'VARIC_ENDPOINT_BASE_URL': 'http://env-host:1'}):
            self.assertEqual(self._url(_LOCAL), f'{_LOCAL}/v1/messages')

    def test_the_env_var_beats_the_empty_default(self):
        with mock.patch.dict(os.environ, {'VARIC_ENDPOINT_BASE_URL': 'http://env-host:1/'}):
            self.assertEqual(self._url(), 'http://env-host:1/v1/messages')

    def test_no_url_anywhere_refuses_with_something_to_press(self):
        for call in (
            lambda: vc.complete('endpoint', 'm', 'k', 'p'),
            lambda: vt.tool_round('endpoint', 'm', 'k', [{'role': 'user', 'content': 'p'}], TOOLS),
        ):
            with self.assertRaises(vc.VendorRefused) as ctx:
                call()
            self.assertEqual(ctx.exception.provider, 'endpoint')
            msg = str(ctx.exception)
            self.assertIn('no server connected', msg)
            self.assertIn('Models page', msg)
            self.assertLess(len(msg), 200)


class KeylessIsACapabilityNotAName(_NoAmbientUrl):
    """The shared "no credential connected" gate reads the registry row, so a server that
    needs no key completes and every hosted vendor still refuses."""

    def test_endpoint_completes_with_no_credential(self):
        r = vc.complete('endpoint', 'm', '', 'p', base_url=_LOCAL, transport=_transport(_REPLY, []))
        self.assertEqual(r.text, 'local-answer')

    def test_a_vendor_without_the_capability_is_still_refused(self):
        for provider in ('anthropic', 'openai', 'google'):
            with self.subTest(provider=provider):
                with self.assertRaises(vc.VendorRefused) as ctx:
                    vc.complete(provider, 'm', '', 'p')
                self.assertIn('connect', str(ctx.exception).lower())

    def test_the_capability_is_declared_where_a_surface_can_read_it(self):
        self.assertTrue(vc.REGISTRY['endpoint'].can('keyless'))
        self.assertTrue(vc.REGISTRY['endpoint'].can('endpoint-target'))
        for provider in ('anthropic', 'openai', 'google'):
            self.assertFalse(vc.REGISTRY[provider].can('keyless'))
            self.assertFalse(vc.REGISTRY[provider].can('endpoint-target'))


class OnlyTheProjectsOwnServerMayBePointedSomewhereElse(unittest.TestCase):
    """A fixed vendor's host is an INSTALL-level fact, not a per-call one.

    An earlier cut of this work gave the override to every vendor, reasoning that an
    enterprise pointing anthropic at a Bedrock/LiteLLM gateway was the same mechanism
    (docs/private/ON_PREM_PLAN.md G1). An architectural read refused it, and was right twice:
    G1's seven sites are in `services/backend` and construct SDK clients with no base_url,
    so a per-call override buys that gap nothing; and `urlguard` vets an address on the way
    INTO storage, not here — so an ungated override on every vendor is an unvetted egress
    the moment any caller passes one. The install lever still exists and is the right one:
    the `(env var, default)` row in `base._BASE_URLS`.

    Refused loudly rather than ignored, because a caller whose host was silently dropped
    would go and debug the server."""

    def test_a_fixed_vendor_refuses_to_be_redirected(self):
        for provider, model in (('anthropic', 'claude-x'), ('openai', 'gpt-x'), ('google', 'g-x')):
            with self.subTest(provider=provider):
                with self.assertRaises(vc.VendorRefused) as caught:
                    vc.complete(
                        provider, model, 'k', 'p', base_url='https://gw.internal/', transport=None
                    )
                self.assertIn('fixed address', str(caught.exception))
                self.assertEqual(caught.exception.provider, provider)

    def test_the_tool_leg_refuses_it_too(self):
        with self.assertRaises(vc.VendorRefused):
            vt.tool_round(
                'anthropic',
                'claude-x',
                'k',
                [{'role': 'user', 'content': 'p'}],
                TOOLS,
                base_url='https://gw.internal/',
                transport=None,
            )

    def test_a_fixed_vendor_still_works_when_nobody_redirects_it(self):
        """The guard reads the ARGUMENT, so the ordinary call is untouched."""
        seen = []
        vc.complete('anthropic', 'claude-x', 'k', 'p', transport=_transport(_REPLY, seen))
        self.assertEqual(str(seen[0].url), 'https://api.anthropic.com/v1/messages')

    def test_the_install_level_lever_still_points_a_fixed_vendor(self):
        """The gateway case did not go away -- it moved back to where it belongs."""
        seen = []
        with mock.patch.dict(
            os.environ, {'VARIC_ANTHROPIC_BASE_URL': 'https://gw.internal/anthropic'}
        ):
            vc.complete('anthropic', 'claude-x', 'k', 'p', transport=_transport(_REPLY, seen))
        self.assertEqual(str(seen[0].url), 'https://gw.internal/anthropic/v1/messages')


if __name__ == '__main__':
    unittest.main()


class TheWireCarriesNoAnthropicOnlyExtensions(unittest.TestCase):
    """PROMPT-CACHE BREAKPOINTS ARE ANTHROPIC'S, AND THIS VENDOR IS EVERY SERVER.

    `cache_control` made every request cheaper on one vendor and unreachable on another:
    Groq answers `400 property 'cache_control' is unsupported` and refuses the whole call
    rather than ignoring a key it does not know. Ollama tolerated it, which is how a
    one-server proof hid a protocol assumption for four commits.

    Asserted on the PAYLOAD rather than on a returned value, because the defect is a key
    that should not be on the wire at all — a test that only checked the answer would pass
    against any server lenient enough to ignore it.
    """

    def _sent(self, fn):
        seen = []
        fn(
            _transport(
                {'content': [{'type': 'text', 'text': 'ok'}], 'stop_reason': 'end_turn'}, seen
            )
        )
        return json.loads(seen[0].content)

    def test_a_completion_sends_no_cache_control_anywhere(self):
        sent = self._sent(
            lambda t: endpoint._complete_endpoint(
                'endpoint/m', 'k', 'sys', 'hi', 16, 5, t, base_url='https://box.example'
            )
        )
        self.assertNotIn('cache_control', sent)
        self.assertNotIn('cache_control', json.dumps(sent))

    def test_a_tool_round_sends_no_cache_control_anywhere(self):
        tools = [{'name': 'ping', 'description': 'p', 'input_schema': {'type': 'object'}}]
        sent = self._sent(
            lambda t: endpoint._round_endpoint(
                'endpoint/m',
                'k',
                [{'role': 'user', 'content': 'hi'}],
                tools,
                'sys',
                16,
                5,
                t,
                base_url='https://box.example',
            )
        )
        self.assertNotIn('cache_control', sent)
        self.assertNotIn('cache_control', json.dumps(sent))
        # …and the system prompt is still SENT, as a plain string rather than as the
        # marked block shape — dropping the extension must not drop the content.
        self.assertEqual(sent['system'], 'sys')
