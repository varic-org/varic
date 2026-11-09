"""Tool names on the wire: `<server>__<tool>`, one namespace for every vendor (D6).

Run from services/:
    python -m unittest llm_core.sources.tests.test_names -v

Hermetic. Google matches tool results by NAME and mints `name::N` ids, so two servers
each exposing `search` would collide without the prefix; every vendor caps a tool name at
64 characters, so the two halves are capped so the whole always fits.
"""

import unittest

from ..names import dedupe, namespaced, wire_name


class TheServerHalf(unittest.TestCase):
    def test_a_name_survives_as_a_wire_identifier(self):
        self.assertEqual(wire_name('Acme Logs (prod)'), 'Acme-Logs--prod')
        self.assertEqual(wire_name('sentry'), 'sentry')

    def test_it_is_never_empty(self):
        self.assertEqual(wire_name(''), 'source')
        self.assertEqual(wire_name('   '), 'source')
        self.assertEqual(wire_name(None), 'source')

    def test_it_is_capped_at_24(self):
        self.assertEqual(len(wire_name('x' * 80)), 24)

    def test_non_ascii_letters_are_not_wire_characters(self):
        """`str.isalnum()` is Unicode-aware; the vendors' name grammars are ASCII. A `é`
        that survived would 400 the WHOLE tools list on every vendor."""
        self.assertEqual(wire_name('Café logs'), 'Caf--logs')
        self.assertEqual(wire_name('日本語'), 'source')

    def test_a_digit_leading_name_gets_an_underscore(self):
        """Gemini: a function name must start with a letter or an underscore."""
        self.assertEqual(wire_name('3scale'), '_3scale')
        got = wire_name('3' * 80)
        self.assertEqual(len(got), 24)
        self.assertTrue(got.startswith('_'))


class TheWholeName(unittest.TestCase):
    def test_server_and_tool_are_joined_with_a_double_underscore(self):
        self.assertEqual(namespaced('sentry', 'search_issues'), 'sentry__search_issues')

    def test_a_catalog_name_can_never_be_produced(self):
        """`read_file` is not a valid namespaced name, so a source tool cannot shadow a
        catalog tool whatever a vendor calls it."""
        self.assertNotEqual(namespaced('read', 'file'), 'read_file')
        self.assertIn('__', namespaced('read', 'file'))

    def test_the_whole_name_fits_every_vendors_64_character_limit(self):
        got = namespaced('s' * 80, 't' * 80)
        self.assertLessEqual(len(got), 64)
        self.assertEqual(got, 's' * 24 + '__' + 't' * 38)

    def test_a_tool_name_with_wire_hostile_characters_is_sanitised(self):
        self.assertEqual(namespaced('logs', 'search issues!'), 'logs__search-issues')


class Deduplication(unittest.TestCase):
    def test_distinct_names_pass_through_untouched(self):
        self.assertEqual(dedupe(['a__x', 'a__y']), ['a__x', 'a__y'])

    def test_a_collision_gets_a_numbered_suffix_in_order(self):
        """Two connections named `Sentry` and `sentry` sanitise the same; the report must
        still say which one a call went to."""
        self.assertEqual(dedupe(['s__t', 's__t', 's__t']), ['s__t', 's__t-2', 's__t-3'])

    def test_a_suffix_never_pushes_a_name_past_64(self):
        long = 's' * 24 + '__' + 't' * 38
        got = dedupe([long, long])
        self.assertEqual(got[0], long)
        self.assertLessEqual(len(got[1]), 64)
        self.assertTrue(got[1].endswith('-2'))
        self.assertNotEqual(got[0], got[1])


if __name__ == '__main__':
    unittest.main()
