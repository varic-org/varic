"""`python -m llm_core.providers` must answer the question the two env keys make hard.

The dark launch intersects VARIC_HTTP_PROVIDERS with VARIC_HTTP_SURFACES, so "will GPT
serve chat on this box?" has four possible answers and, before this, no way to see which
one you had. These tests pin the grid AND the reason attached to each dark cell — a table
that says "dark" without saying which key withheld it is the same dead end as reading the
env by hand.
"""

import unittest
from unittest import mock

from .. import __main__ as dump


def _routing(providers='', surfaces=''):
    env = {'VARIC_HTTP_PROVIDERS': providers, 'VARIC_HTTP_SURFACES': surfaces}
    with mock.patch.dict('os.environ', env, clear=False):
        return {(s, p): (serves, reason) for s, p, serves, reason in dump.routing()}


class TheGridIsTheIntersection(unittest.TestCase):
    def test_nothing_serves_when_neither_key_is_set(self):
        grid = _routing()
        self.assertTrue(all(not serves for serves, _ in grid.values()))

    def test_a_vendor_alone_serves_nothing(self):
        # The whole point of two keys: lighting a vendor does not light a surface.
        grid = _routing(providers='openai')
        self.assertFalse(grid[('chat', 'openai')][0])
        self.assertIn('VARIC_HTTP_SURFACES', grid[('chat', 'openai')][1])

    def test_a_surface_alone_serves_nothing(self):
        grid = _routing(surfaces='chat')
        self.assertFalse(grid[('chat', 'openai')][0])
        self.assertIn('VARIC_HTTP_PROVIDERS', grid[('chat', 'openai')][1])

    def test_both_keys_light_exactly_their_intersection(self):
        grid = _routing(providers='openai,google', surfaces='chat,extract')
        self.assertTrue(grid[('chat', 'openai')][0])
        self.assertTrue(grid[('extract', 'google')][0])
        self.assertFalse(grid[('chat', 'anthropic')][0], 'a vendor not named must stay dark')
        self.assertFalse(grid[('consul', 'openai')][0], 'a surface not named must stay dark')

    def test_every_dark_cell_says_which_key_withheld_it(self):
        grid = _routing(providers='openai', surfaces='chat')
        for (surface, provider), (serves, reason) in grid.items():
            if serves:
                continue
            self.assertTrue(
                'VARIC_HTTP_PROVIDERS' in reason
                or 'VARIC_HTTP_SURFACES' in reason
                or 'neither key' in reason,
                f'{surface}/{provider} is dark for an unexplained reason: {reason!r}',
            )


class TheOutputIsUsable(unittest.TestCase):
    def test_json_mode_emits_one_row_per_cell(self):
        import io
        import json
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with mock.patch.dict(
            'os.environ',
            {'VARIC_HTTP_PROVIDERS': 'openai', 'VARIC_HTTP_SURFACES': 'chat'},
            clear=False,
        ):
            with redirect_stdout(buf):
                dump.main(['--json'])
        rows = json.loads(buf.getvalue())
        # One row per CELL, derived rather than a literal vendor count: the grid's
        # contract is surfaces x registry, and hard-coding the width makes every new
        # vendor look like a regression here instead of a row in registry.py.
        self.assertEqual(len(rows), len(dump.KNOWN_SURFACES) * len(dump.REGISTRY))
        served = [r for r in rows if r['serves']]
        self.assertEqual(
            served,
            [
                {
                    'surface': 'chat',
                    'provider': 'openai',
                    'serves': True,
                    'reason': 'both keys name it',
                }
            ],
        )

    def test_the_table_names_every_surface_and_vendor(self):
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            dump.main([])
        text = buf.getvalue()
        for surface in dump.KNOWN_SURFACES:
            self.assertIn(surface, text)
        for provider in ('anthropic', 'openai', 'google'):
            self.assertIn(provider, text)


if __name__ == '__main__':
    unittest.main()
