"""The prompt-cache breakpoints every Anthropic request builder places, pinned.

`vendor_http.cached_prefix` is the ONE place the marker shape lives: the system text as
a block list with the breakpoint on its last block, the tool list with the breakpoint on
its last definition. What these tests protect is the part a real run cannot see cheaply —
that the markers land where the API reads them, that a caller's own tool dicts are never
mutated (a marker that sticks to a runtime's dict follows a withdrawn tool and doubles
up), and that a request with no tools sends no `tools` key at all, because the tool-free
step's request is tuned and must not change.

Hermetic: no key, no network. Whether the API honours the markers is the live proof
recorded in the PR (BUILDING_SMART_FEATURES R1).
"""

import json
import unittest

from llm_core import vendor_http
from llm_core import vendor_tools as vt

from .test_vendor_tools import (
    _ANT_R1,
    _ANT_R2,
    _GOO_R1,
    _GOO_R2,
    _OAI_R1,
    _OAI_R2,
    _drive_two_rounds,
    _transport,
)

_TOOLS = [
    {'name': 'a', 'description': 'A.', 'input_schema': {'type': 'object'}},
    {'name': 'b', 'description': 'B.', 'input_schema': {'type': 'object'}},
]


def _markers(obj):
    return json.dumps(obj).count('"cache_control"')


class CachedPrefixTests(unittest.TestCase):
    def test_system_is_one_text_block_carrying_the_breakpoint(self):
        got = vendor_http.cached_prefix('sys')
        self.assertEqual(
            got,
            {'system': [{'type': 'text', 'text': 'sys', 'cache_control': {'type': 'ephemeral'}}]},
        )

    def test_the_last_tool_carries_the_breakpoint_and_the_others_do_not(self):
        got = vendor_http.cached_prefix('sys', _TOOLS)
        self.assertEqual([t['name'] for t in got['tools']], ['a', 'b'])
        self.assertNotIn('cache_control', got['tools'][0])
        self.assertEqual(got['tools'][1]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(_markers(got), 2)

    def test_the_callers_tool_dicts_are_not_mutated(self):
        tools = [dict(t) for t in _TOOLS]
        vendor_http.cached_prefix('sys', tools)
        self.assertEqual(tools, _TOOLS)
        # a withdrawn tool moves the breakpoint to the new last, and only there
        again = vendor_http.cached_prefix('sys', tools[:1])
        self.assertEqual(again['tools'][0]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(_markers(again['tools']), 1)

    def test_an_empty_tool_list_is_sent_bare_and_none_omits_the_key(self):
        self.assertEqual(vendor_http.cached_prefix('sys', [])['tools'], [])
        self.assertNotIn('tools', vendor_http.cached_prefix('sys'))
        self.assertNotIn('tools', vendor_http.cached_prefix('sys', None))

    def test_no_system_means_no_system_key(self):
        self.assertEqual(vendor_http.cached_prefix('', _TOOLS).keys(), {'tools'})

    def test_the_ttl_is_the_five_minute_default(self):
        # A tool loop's rounds arrive seconds apart; the 1h TTL doubles the write price
        # for nothing. `ephemeral` with no `ttl` is the 5-minute entry.
        self.assertEqual(vendor_http.CACHE_CONTROL, {'type': 'ephemeral'})


class AnthropicPromptCache(unittest.TestCase):
    """The breakpoints on the anthropic wire: the last tool, the last system block, and
    the top-level automatic one for the growing transcript — three of the four slots —
    with the rendered `tools` + `system` bytes identical from round to round, so round
    two READS what round one wrote."""

    def _prefix(self, body):
        return json.dumps({'tools': body['tools'], 'system': body['system']}, sort_keys=True)

    def test_the_markers_land_and_the_prefix_repeats_byte_for_byte(self):
        seen, _r1, _r2 = _drive_two_rounds('anthropic', 'claude-x', [_ANT_R1, _ANT_R2])
        one, two = (json.loads(r.content) for r in seen)
        self.assertEqual(one['tools'][-1]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(
            one['system'], [{'type': 'text', 'text': 's', 'cache_control': {'type': 'ephemeral'}}]
        )
        self.assertEqual(one['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(self._prefix(one), self._prefix(two))
        self.assertLessEqual(json.dumps(two).count('"cache_control"'), 4)

    def test_no_tools_and_no_system_place_no_marker_there(self):
        seen = []
        vt.tool_round(
            'anthropic',
            'claude-x',
            'k',
            [{'role': 'user', 'content': 'hi'}],
            [],
            transport=_transport([_ANT_R2], seen),
        )
        body = json.loads(seen[0].content)
        self.assertEqual(body['tools'], [])
        self.assertNotIn('system', body)
        self.assertEqual(body['cache_control'], {'type': 'ephemeral'})

    def test_the_cache_counts_ride_on_the_result(self):
        """Once the prefix caches, `input_tokens` is only the uncached remainder: a
        consumer that sums it alone under-reports the prompt. The two cache counts ride
        beside it, and the other wires — which report no such count — carry None, never
        a confident zero."""
        reply = {
            **_ANT_R2,
            'usage': {
                'input_tokens': 50,
                'output_tokens': 4,
                'cache_read_input_tokens': 3000,
                'cache_creation_input_tokens': 700,
            },
        }
        r = vt.tool_round(
            'anthropic',
            'claude-x',
            'k',
            [{'role': 'user', 'content': 'hi'}],
            [],
            transport=_transport([reply], []),
        )
        self.assertEqual(
            (r.input_tokens, r.cache_read, r.cache_write, r.output_tokens), (50, 3000, 700, 4)
        )
        for provider, model, reply in (
            ('openai', 'gpt-x', _OAI_R2),
            ('google', 'gemini-x', _GOO_R2),
        ):
            with self.subTest(provider=provider):
                r = vt.tool_round(
                    provider,
                    model,
                    'k',
                    [{'role': 'user', 'content': 'hi'}],
                    [],
                    transport=_transport([reply], []),
                )
                self.assertIsNone(r.cache_read)
                self.assertIsNone(r.cache_write)

    def test_the_other_vendors_wires_carry_no_marker(self):
        for provider, model, replies in (
            ('openai', 'gpt-x', [_OAI_R1, _OAI_R2]),
            ('google', 'gemini-x', [_GOO_R1, _GOO_R2]),
        ):
            with self.subTest(provider=provider):
                seen, _, _ = _drive_two_rounds(provider, model, replies)
                for req in seen:
                    self.assertNotIn('cache_control', req.content.decode())


if __name__ == '__main__':
    unittest.main()
