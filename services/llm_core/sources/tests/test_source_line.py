"""`source_line` — the one line a model reads about each source, and a preset's guide on it.

Run from services:
    python -m unittest llm_core.sources.tests.test_source_line -v

Hermetic: plain dicts and the real preset registry; nothing is dialled.
"""

import unittest

from integrations.mcp import cubeapm, guide_for

from ..runtime import source_line


class TheServersOwnWords(unittest.TestCase):
    def test_the_first_line_of_the_servers_instructions_wins(self):
        self.assertEqual(source_line({'name': 'logs'}, '\n  Acme logs.\nMore.'), 'Acme logs.')

    def test_a_silent_server_falls_back_to_its_name_and_preset(self):
        self.assertEqual(source_line({'name': 'logs'}), 'logs')
        self.assertEqual(source_line({'name': 'errs', 'preset': 'sentry'}), 'errs (sentry)')


class APresetsGuide(unittest.TestCase):
    def test_cubeapms_guide_is_appended_to_the_servers_own_line(self):
        got = source_line({'name': 'apm', 'preset': 'cubeapm'}, 'CubeAPM MCP server.')
        self.assertEqual(got, f'CubeAPM MCP server. — {cubeapm.PRESET.guide}')
        self.assertIn('PromQL', got)

    def test_and_to_the_fallback_when_the_server_says_nothing(self):
        got = source_line({'name': 'apm', 'preset': 'cubeapm'})
        self.assertTrue(got.startswith('apm (cubeapm) — '))

    def test_no_guide_no_suffix(self):
        # Sentry has no guide; an unknown or non-string preset is no guide, never an error.
        self.assertEqual(guide_for('sentry'), '')
        self.assertEqual(guide_for('nope'), '')
        self.assertEqual(guide_for(None), '')
        self.assertEqual(guide_for(['cubeapm']), '')
        self.assertEqual(source_line({'name': 'x', 'preset': 'nope'}), 'x (nope)')


if __name__ == '__main__':
    unittest.main()
