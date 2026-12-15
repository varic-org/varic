"""The resolver that turns a stored connection into a target — and the two refusals it owes.

Hermetic (MockTransport, no network, no credential, no spend). It takes VALUES, never a
project: each plane reads its own storage shape and hands the same three over. What it pins:

  * a project with a connection resolves to its URL and its token, and that pair actually
    reaches the wire — the cell six commits of `endpoint` work left open;
  * a project with no connection is refused BY NAME, even with an install-level
    `VARIC_ENDPOINT_BASE_URL` exported, because a silent fall-back onto whatever that names
    is the failure the whole feature would be;
  * the URL guard runs AT CALL TIME against the plane the project runs on NOW, so an address
    stored under the local plane's rules and later moved to the cloud plane is refused with
    the guard's own sentence rather than dialled;
  * an ordinary Anthropic project is untouched — same key, no base URL, byte-identical call.

Run from services/:
    python3 -m pytest llm_core/providers/tests/test_target.py -q
"""

import os
import unittest
from unittest import mock

import httpx

from credentials_core import private_reach
from credentials_core.serverprobe import NO_TOOLS

from .. import target
from ..base import NO_SERVER_CONNECTED, SERVER_CANNOT_USE_TOOLS
from ..vendor_complete import VendorRefused, complete

_HOST = 'http://127.0.0.1:11434'
_TOKEN = 'sk-local-xyz'

_REPLY = {
    'model': 'qwen2.5-coder:7b',
    'content': [{'type': 'text', 'text': 'from my own box'}],
    'usage': {'input_tokens': 4, 'output_tokens': 5},
    'stop_reason': 'end_turn',
}


def _conn(base_url='', token='', execution_mode='local', tool_support='') -> dict:
    """What a HOST hands over: three values under one spelling, never a project. Each
    plane's own reader (`orchestrator.harness_endpoint.connection`,
    `devtools.vendor_route.connection`) builds this dict from its own storage shape."""
    return {
        'base_url': base_url,
        'token': token,
        'execution_mode': execution_mode,
        'tool_support': tool_support,
    }


class NoAmbientUrl(unittest.TestCase):
    """`VARIC_ENDPOINT_BASE_URL` is under test in one case and must not leak into the rest,
    so a developer's own export cannot decide what these assertions see."""

    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop('VARIC_ENDPOINT_BASE_URL', None)
        self.addCleanup(self._env.stop)


class ReadingTheProject(NoAmbientUrl):
    def test_a_connected_project_resolves_to_its_url_and_token(self):
        self.assertEqual(target.endpoint_target(_HOST, _TOKEN), (_HOST, _TOKEN))

    def test_a_project_with_no_connection_resolves_to_none(self):
        self.assertIsNone(target.endpoint_target(''))

    def test_a_store_written_before_the_fields_existed_resolves_to_none(self):
        # The true answer for a shape that predates the feature: no connection. Both hosts
        # default their read to empty, which arrives here as exactly this.
        self.assertIsNone(target.endpoint_target(None, None))

    def test_a_typed_url_is_normalised_the_way_the_wire_normalises_it(self):
        # A pasted address can carry whitespace and a trailing slash; `_base_url` and
        # `probe_url` strip both off the same stored value. A third rule here is how a
        # connection tests green and cannot run.
        self.assertEqual(target.endpoint_target(f'  {_HOST}/ ', '')[0], _HOST)

    def test_a_keyless_server_resolves_with_an_empty_token(self):
        self.assertEqual(target.endpoint_target(_HOST), (_HOST, ''))


class OrdinaryVendorsAreUntouched(NoAmbientUrl):
    """The unchanged path, asserted rather than hoped for."""

    def test_anthropic_gets_its_own_key_back_and_no_base_url(self):
        self.assertEqual(target.resolve('anthropic', 'sk-ant-1', **_conn()), (None, 'sk-ant-1'))

    def test_a_fixed_address_vendor_is_unchanged_even_on_a_connected_project(self):
        # A project may have its own server connected AND run an openai model. The server is
        # not openai's business, and openai would refuse the override anyway.
        self.assertEqual(
            target.resolve('openai', 'sk-oai-1', **_conn(_HOST, _TOKEN)), (None, 'sk-oai-1')
        )

    def test_an_unknown_vendor_passes_through_for_vendor_complete_to_refuse(self):
        self.assertEqual(target.resolve('nosuchvendor', 'k', **_conn()), (None, 'k'))

    def test_a_caller_that_hands_over_no_connection_at_all_is_the_unchanged_path(self):
        # Every non-endpoint surface calls this with the values its host read; a host with
        # no such storage passes none, and that must stay the byte-identical call.
        self.assertEqual(target.resolve('openai', 'sk-oai-1'), (None, 'sk-oai-1'))


class TheProjectsOwnServer(NoAmbientUrl):
    def test_a_connected_local_project_resolves_to_its_server_and_token(self):
        self.assertEqual(target.resolve('endpoint', '', **_conn(_HOST, _TOKEN)), (_HOST, _TOKEN))

    def test_the_projects_token_wins_over_whatever_key_the_caller_had(self):
        # The caller's key is the provider-map read, which holds nothing for this vendor.
        self.assertEqual(target.resolve('endpoint', 'stale', **_conn(_HOST, _TOKEN))[1], _TOKEN)


class RefusesRatherThanFallingBack(NoAmbientUrl):
    def test_no_connection_refuses_by_name(self):
        with self.assertRaises(VendorRefused) as caught:
            target.resolve('endpoint', '', **_conn())
        self.assertEqual(caught.exception.provider, 'endpoint')
        self.assertEqual(str(caught.exception), NO_SERVER_CONNECTED)

    def test_an_install_level_base_url_does_not_stand_in_for_a_connection(self):
        # THE FALL-BACK THIS EXISTS TO PREVENT. `_base_url` would happily answer with the
        # env var, and a project whose connection was deleted would go on completing
        # against an address nobody chose for it.
        with mock.patch.dict(os.environ, {'VARIC_ENDPOINT_BASE_URL': 'http://someone-else'}):
            with self.assertRaises(VendorRefused) as caught:
                target.resolve('endpoint', '', **_conn())
        self.assertEqual(str(caught.exception), NO_SERVER_CONNECTED)


class TheGuardRunsAtCallTime(NoAmbientUrl):
    """The review's finding: a one-time gate is not an invariant."""

    def test_a_local_project_may_reach_its_own_loopback(self):
        self.assertEqual(target.resolve('endpoint', '', **_conn(_HOST, _TOKEN))[0], _HOST)

    def test_the_same_stored_url_is_refused_once_the_project_runs_on_the_cloud_plane(self):
        # Stored on a laptop, moved to the cloud plane. No cloud guard ever saw this URL.
        with self.assertRaises(VendorRefused) as caught:
            target.resolve('endpoint', '', **_conn(_HOST, _TOKEN, execution_mode='cloud'))
        self.assertEqual(caught.exception.provider, 'endpoint')
        self.assertEqual(
            str(caught.exception), private_reach.refusal(private_reach.NEVER, '127.0.0.1')
        )

    def test_a_cloud_project_pointed_at_a_private_https_host_is_refused(self):
        moved = _conn('https://127.0.0.1:8443', _TOKEN, execution_mode='cloud')
        with self.assertRaises(VendorRefused) as caught:
            target.resolve('endpoint', '', **moved)
        self.assertEqual(
            str(caught.exception), private_reach.refusal(private_reach.NEVER, '127.0.0.1')
        )

    def test_a_project_of_unknown_plane_is_judged_by_the_stricter_rule(self):
        # A connection carrying no plane at all — the shape that must NOT be granted a
        # private address by default.
        with self.assertRaises(VendorRefused) as caught:
            target.resolve('endpoint', '', **_conn(_HOST, _TOKEN, execution_mode=''))
        self.assertEqual(
            str(caught.exception), private_reach.refusal(private_reach.NEVER, '127.0.0.1')
        )


class ItReachesTheWire(NoAmbientUrl):
    """End to end through the real entry point: resolved pair in, request out."""

    def test_the_resolved_target_is_the_host_the_call_goes_to(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=_REPLY)

        base_url, api_key = target.resolve('endpoint', '', **_conn(_HOST, _TOKEN))
        result = complete(
            'endpoint',
            'qwen2.5-coder:7b',
            api_key,
            'hello',
            transport=httpx.MockTransport(handler),
            base_url=base_url,
        )
        self.assertEqual(result.text, 'from my own box')
        self.assertEqual(str(seen[0].url), f'{_HOST}/v1/messages')
        # Both spellings, because the servers disagree about which they read.
        self.assertEqual(seen[0].headers['x-api-key'], _TOKEN)
        self.assertEqual(seen[0].headers['authorization'], f'Bearer {_TOKEN}')

    def test_a_keyless_server_is_called_with_no_auth_header_at_all(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=_REPLY)

        base_url, api_key = target.resolve('endpoint', '', **_conn(_HOST))
        complete(
            'endpoint',
            'qwen3:8b',
            api_key,
            'hello',
            transport=httpx.MockTransport(handler),
            base_url=base_url,
        )
        self.assertNotIn('x-api-key', seen[0].headers)
        self.assertNotIn('authorization', seen[0].headers)


class ATooledTurnNeedsAServerThatTools(NoAmbientUrl):
    """THE SILENT SUCCESS, one layer up from the probe that discovered it.

    Ollama's Messages shim does not translate a tool call: the model produces a perfectly
    formed one and the server hands it back as TEXT, `stop_reason: end_turn`. Through our
    own wire that is `RoundResult(tool_calls=[], ...)` — so a step that SELECTED tools runs,
    reads nothing, and reports success. Measured on the real box, 2026-09-15.

    So the connect probe records what the server did, and a turn that NEEDS tools refuses
    by name rather than running blind. Three rules hold this honest:

      * only `no-tools` refuses. `unknown` and an absent value are the same answer — we
        could not ask — and refusing on absence would break every server connected before
        this landed. The read is `== NO_TOOLS`, never `not tools`;
      * a TOOL-FREE turn on the same connection is untouched. The limit is about tools, and
        taking chat away to protect a workflow step would be the wrong half;
      * it is the `endpoint-target` CAPABILITY that is asked, never a vendor name — an
        ordinary vendor at a fixed address never reaches this branch at all.
    """

    def test_a_tooled_turn_on_a_server_that_cannot_tool_is_refused_by_name(self):
        conn = _conn(_HOST, _TOKEN, tool_support=NO_TOOLS)
        with self.assertRaises(VendorRefused) as caught:
            target.resolve('endpoint', '', needs_tools=True, **conn)
        self.assertEqual(caught.exception.provider, 'endpoint')
        self.assertEqual(str(caught.exception), SERVER_CANNOT_USE_TOOLS)

    def test_the_refusal_says_what_will_not_work_and_what_fixes_it(self):
        """A refusal a person cannot act on is a silent failure with extra steps. LiteLLM in
        front of the same model emits a real tool call, and it is the fix the connect form
        already names for the neighbouring case."""
        self.assertIn('LiteLLM', SERVER_CANNOT_USE_TOOLS)
        self.assertNotIn('tool_use', SERVER_CANNOT_USE_TOOLS)
        self.assertNotIn('Ollama', SERVER_CANNOT_USE_TOOLS)

    def test_a_tool_free_turn_on_the_very_same_connection_still_runs(self):
        conn = _conn(_HOST, _TOKEN, tool_support=NO_TOOLS)
        self.assertEqual(target.resolve('endpoint', '', **conn), (_HOST, _TOKEN))

    def test_a_server_that_tools_runs_a_tooled_turn(self):
        conn = _conn(_HOST, _TOKEN, tool_support='tools')
        self.assertEqual(target.resolve('endpoint', '', needs_tools=True, **conn), (_HOST, _TOKEN))

    def test_unknown_refuses_nothing(self):
        """Both spellings: the probe's own word, and the empty string a connection stored
        before this field existed holds. Neither is evidence, and neither may cost anyone
        a step that works."""
        for unknown in ('unknown', ''):
            with self.subTest(unknown or '(absent)'):
                conn = _conn(_HOST, _TOKEN, tool_support=unknown)
                self.assertEqual(
                    target.resolve('endpoint', '', needs_tools=True, **conn), (_HOST, _TOKEN)
                )

    def test_a_vendor_at_a_fixed_address_never_reaches_this_question(self):
        """`anthropic` is not dialled per project, so nothing about a stored connection —
        including a `no-tools` annotation left by an old server — may touch its call."""
        conn = _conn(_HOST, _TOKEN, tool_support=NO_TOOLS)
        self.assertEqual(
            target.resolve('anthropic', 'sk-ant', needs_tools=True, **conn), (None, 'sk-ant')
        )

    def test_no_server_connected_still_wins_over_the_tool_refusal(self):
        """Two refusals, and the order is the one a person can act on: "connect a server"
        comes before "that server cannot do this", because there is no server yet."""
        with self.assertRaises(VendorRefused) as caught:
            target.resolve('endpoint', '', needs_tools=True, **_conn(tool_support=NO_TOOLS))
        self.assertEqual(str(caught.exception), NO_SERVER_CONNECTED)

    def test_a_caller_that_hands_over_no_annotation_at_all_is_the_unchanged_path(self):
        self.assertEqual(
            target.resolve(
                'endpoint',
                '',
                base_url=_HOST,
                token=_TOKEN,
                execution_mode='local',
                needs_tools=True,
            ),
            (_HOST, _TOKEN),
        )


if __name__ == '__main__':
    unittest.main()
