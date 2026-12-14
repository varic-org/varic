"""What an OpenRouter call cost, read out of its answer as the bytes go past.

The answer is a Chat Completions SSE stream (usage on its final chunk) or one JSON body. The
price is `usage.cost`; on a BYOK key, plus `usage.cost_details.upstream_inference_cost`. Any
part that is not a price -- missing, bool, NaN, Inf, negative -- leaves the call unpriced.

Run from services/:
    python -m unittest llm_core.tests.test_usage_tap -v
"""

import json
import unittest

from llm_core.usage_tap import UsageTap, billed


def sse(*events):
    return (
        b''.join(b'data: ' + json.dumps(e).encode() + b'\n\n' for e in events) + b'data: [DONE]\n\n'
    )


DELTA = {'id': 'gen-1', 'choices': [{'index': 0, 'delta': {'content': 'hi'}}]}
LAST = {'id': 'gen-1', 'choices': [], 'usage': {'prompt_tokens': 7, 'completion_tokens': 1,
                                               'cost': 0.0021}}  # fmt: skip


def read(raw, content_type='text/event-stream', size=None):
    tap = UsageTap(content_type)
    for i in range(0, len(raw), size or len(raw) or 1):
        tap.feed(raw[i : i + (size or len(raw))])
    return tap.cost()


class Reading(unittest.TestCase):
    def test_a_stream_is_priced_off_its_final_usage(self):
        self.assertEqual(read(sse(DELTA, DELTA, LAST)), 0.0021)

    def test_lines_split_across_chunks_read_the_same(self):
        for size in (1, 3, 17):
            with self.subTest(size=size):
                self.assertEqual(read(sse(DELTA, LAST), size=size), 0.0021)

    def test_the_last_usage_wins(self):
        early = {**LAST, 'usage': {'cost': 9.0}}
        self.assertEqual(read(sse(early, DELTA, LAST)), 0.0021)

    def test_a_json_body(self):
        body = json.dumps({'id': 'gen-1', 'choices': [], 'usage': LAST['usage']}).encode()
        self.assertEqual(read(body, 'application/json', size=5), 0.0021)

    def test_a_byok_call_adds_what_the_upstream_vendor_billed(self):
        usage = {'cost': 0.0001, 'is_byok': True, 'cost_details': {'upstream_inference_cost': 0.02}}
        self.assertAlmostEqual(read(sse(DELTA, {**LAST, 'usage': usage})), 0.0201)

    def test_no_usage_or_garbage_is_unpriced(self):
        for raw in (sse(DELTA), b'data: {not json\n\ndata: [DONE]\n\n', b'', b'\xff\xfe'):
            with self.subTest(raw=raw):
                self.assertIsNone(read(raw))
        self.assertIsNone(read(b'{"usage": ', 'application/json'))
        self.assertIsNone(read(b'[1, 2]', 'application/json'))

    def test_a_stream_is_whole_at_done_however_late_it_closes(self):
        tap = UsageTap('text/event-stream')
        raw = sse(DELTA, LAST)
        tap.feed(raw[: raw.index(b'data: [DONE]')])
        self.assertFalse(tap.whole)
        tap.feed(raw[raw.index(b'data: [DONE]') :])
        self.assertTrue(tap.whole)
        self.assertEqual(tap.cost(), 0.0021)

    def test_feeding_never_raises(self):
        tap = UsageTap('text/event-stream')
        tap.feed(None)
        self.assertIsNone(tap.cost())


class Billed(unittest.TestCase):
    def test_anything_that_is_not_a_price_is_unpriced(self):
        for usage in ({'cost': True}, {'cost': float('nan')}, {'cost': float('inf')},
                      {'cost': -0.1}, {'cost': '0.1'}, {'cost': None}, {}, None, [],
                      {'cost': 0.1, 'is_byok': True},
                      {'cost': 0.1, 'is_byok': True, 'cost_details': None},
                      {'cost': 0.1, 'is_byok': True, 'cost_details': {'upstream_inference_cost': None}},
                      {'cost': 0.1, 'is_byok': True, 'cost_details': {'upstream_inference_cost': -1}}):  # fmt: skip
            with self.subTest(usage=usage):
                self.assertIsNone(billed(usage))

    def test_a_price_is_kept_zero_included(self):
        self.assertEqual(billed({'cost': 0}), 0)
        self.assertEqual(billed({'cost': 0.5, 'is_byok': 'yes'}), 0.5)


if __name__ == '__main__':
    unittest.main()
