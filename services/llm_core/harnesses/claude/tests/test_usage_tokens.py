"""usage_tokens: the input a turn actually consumed, cache counters included.

Found live 2026-08-21 driving the desktop app end to end. A Plan turn that had just
read a 74-line file rendered `in 20 · out 463` in the composer, and the cost line
under it is computed from that number. 20 is not a possible input for that turn —
prompt caching had moved the whole prompt into `cache_read_input_tokens`, and the
chat path read `input_tokens` alone.

The runner never had this bug (`runtime_claude.parse_usage` reads all three), and
codex already rides `TurnResult.tokens_cached_input`. These cases pin the
Claude chat path to the same behaviour, and pin the two shapes the SDK has used.
"""

import unittest

from llm_core.harnesses.claude.result import usage_tokens


class _AttrUsage:
    """The attribute shape (the SDK has returned an object, not only a dict)."""

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class TestUsageTokens(unittest.TestCase):
    def test_cached_input_is_counted_not_dropped(self):
        """The live regression: 20 plain + 7,345 cache-read is 7,365 of input."""
        total, out, cached = usage_tokens(
            {
                'input_tokens': 20,
                'cache_read_input_tokens': 7345,
                'cache_creation_input_tokens': 0,
                'output_tokens': 463,
            }
        )
        self.assertEqual(total, 7365)
        self.assertEqual(out, 463)
        # Rides out to TurnResult.tokens_cached_input so pricing bills this SUBSET
        # at the cache-read rate instead of the full input rate.
        self.assertEqual(cached, 7345)

    def test_cache_creation_counts_toward_input(self):
        """A cold turn pays for the cache WRITE — it is input the user was billed for."""
        total, _out, cached = usage_tokens(
            {
                'input_tokens': 12,
                'cache_read_input_tokens': 0,
                'cache_creation_input_tokens': 5000,
                'output_tokens': 40,
            }
        )
        self.assertEqual(total, 5012)
        # Only the READ half is discounted; the write is not, so it must NOT be
        # reported as cached or pricing would bill it at the cheap rate.
        self.assertEqual(cached, 0)

    def test_attribute_shape_reads_the_same(self):
        usage = _AttrUsage(
            input_tokens=20,
            cache_read_input_tokens=7345,
            cache_creation_input_tokens=0,
            output_tokens=463,
        )
        self.assertEqual(usage_tokens(usage), (7365, 463, 7345))

    def test_no_usage_is_unknown_not_zero(self):
        """A subscription turn that reports nothing must render as unknown. Zero
        would be a confident claim that the turn was free."""
        self.assertEqual(usage_tokens(None), (None, None, None))

    def test_usage_without_any_input_counter_stays_unknown(self):
        """Output present, every input counter absent: do not invent an input of 0."""
        total, out, cached = usage_tokens({'output_tokens': 7})
        self.assertIsNone(total)
        self.assertEqual(out, 7)
        self.assertIsNone(cached)

    def test_missing_cache_fields_degrade_to_plain_input(self):
        """A vendor/shape that reports no cache counters is unchanged by this fix."""
        self.assertEqual(usage_tokens({'input_tokens': 900, 'output_tokens': 12}), (900, 12, None))


if __name__ == '__main__':
    unittest.main()
