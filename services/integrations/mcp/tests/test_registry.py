"""The preset registry: one file per MCP preset, discovered, never listed.

Run from services/:
    python -m unittest integrations.mcp.tests.test_registry -v
"""

import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

import integrations.mcp as pkg
from integrations.mcp import PRESETS, preset_for, preset_ids, sentry

_FAKE = """
from integrations.mcp.base import Preset

PRESET = Preset(
    id='fakemcp', name='FakeMCP', blurb='b', url='https://x.test/mcp', address_help='a',
    token_label='t', token_header='Authorization', token_prefix='Bearer ', token_help='h',
    search='fake words',
)
"""


class AuthModes(unittest.TestCase):
    def test_a_preset_that_names_none_is_token_only(self):
        from integrations.mcp.base import Preset

        bare = Preset(id='x', name='X', blurb='b', url='https://x.test/mcp', address_help='a',
                      token_label='t', token_header='Authorization', token_prefix='Bearer ',
                      token_help='h', search='x')  # fmt: skip
        self.assertEqual(bare.auth_modes, ('token',))

    def test_sentry_offers_sign_in_first_then_a_token(self):
        self.assertEqual(sentry.PRESET.auth_modes, ('oauth', 'token'))
        self.assertIn('Personal Tokens', sentry.PRESET.token_help)


class Discovery(unittest.TestCase):
    def test_sentry_is_registered_from_its_own_file(self):
        self.assertIn('sentry', preset_ids())
        self.assertIs(preset_for('sentry'), sentry.PRESET)

    def test_a_file_dropped_into_the_package_is_a_preset_with_no_list_to_edit(self):
        extra = tempfile.mkdtemp(prefix='integrations-preset-')
        self.addCleanup(shutil.rmtree, extra, ignore_errors=True)
        with open(os.path.join(extra, 'fakemcp.py'), 'w', encoding='utf-8') as fh:
            fh.write(textwrap.dedent(_FAKE))
        self.addCleanup(sys.modules.pop, 'integrations.mcp.fakemcp', None)
        with mock.patch.object(pkg, '__path__', [*pkg.__path__, extra]):
            self.assertIn('fakemcp', preset_ids())
            self.assertEqual(PRESETS['fakemcp'].name, 'FakeMCP')
        self.assertNotIn('fakemcp', preset_ids())

    def test_a_file_that_does_not_import_is_skipped_and_named_and_sentry_still_registers(self):
        # One broken fact sheet must not empty Browse — or 500 the catalog route on both
        # planes, which is what one unguarded import did.
        extra = tempfile.mkdtemp(prefix='integrations-preset-broken-')
        self.addCleanup(shutil.rmtree, extra, ignore_errors=True)
        with open(os.path.join(extra, 'broken.py'), 'w', encoding='utf-8') as fh:
            fh.write('this is not python (\n')
        self.addCleanup(sys.modules.pop, 'integrations.mcp.broken', None)
        with mock.patch.object(pkg, '__path__', [*pkg.__path__, extra]):
            with self.assertLogs('integrations.discover', level='WARNING') as logs:
                self.assertIn('sentry', preset_ids())
            self.assertIn('integrations.mcp.broken', '\n'.join(logs.output))

    def test_the_modules_around_the_presets_are_not_presets(self):
        for name in ('base', 'registry'):
            self.assertIsNone(preset_for(name))


class Facts(unittest.TestCase):
    """A preset is copy and wire facts; each field has a shape the form relies on."""

    def test_every_preset_is_whole(self):
        self.assertTrue(preset_ids())
        for preset_id in preset_ids():
            p = preset_for(preset_id)
            with self.subTest(preset=preset_id):
                self.assertEqual(p.id, preset_id)
                self.assertTrue(p.name and p.blurb and p.address_help)
                if 'none' in p.auth_modes:
                    # The person's own server: no vendor address, no credential to ask for.
                    self.assertEqual(p.auth_modes, ('none',))
                    self.assertEqual(p.url, '')
                    self.assertTrue(p.address_placeholder.startswith(('http://', 'https://')))
                    for field in ('token_label', 'token_header', 'token_prefix', 'token_help'):
                        self.assertEqual(getattr(p, field), '', field)
                    continue
                for field in ('url', 'token_label', 'token_header', 'token_help'):
                    self.assertTrue(getattr(p, field), field)
                self.assertTrue(p.url.startswith('https://'), p.url)
                # The prefix is glued straight onto the token, so its trailing space is data.
                self.assertTrue(
                    p.token_prefix == '' or p.token_prefix.endswith(' '), p.token_prefix
                )
                # Browse lowercases the query and matches words; the key must already be that.
                self.assertEqual(p.search, p.search.lower().strip())
                self.assertIn(preset_id, p.search.split())

    def test_search_words_hold_for_a_no_credential_preset_too(self):
        for preset_id in preset_ids():
            p = preset_for(preset_id)
            with self.subTest(preset=preset_id):
                self.assertEqual(p.search, p.search.lower().strip())
                self.assertIn(preset_id, p.search.split())

    def test_cubeapm_is_the_customers_own_server_and_takes_no_credential(self):
        # docs.cubeapm.com/mcp-server: http://<host>:3140/mcp, no auth, read-only tools.
        from integrations.mcp import cubeapm

        p = cubeapm.PRESET
        self.assertIs(preset_for('cubeapm'), p)
        self.assertEqual(p.auth_modes, ('none',))
        self.assertEqual(p.url, '')
        self.assertTrue(p.address_placeholder.endswith(':3140/mcp'))
        # Where it usually lives decides whether it is reachable: the field says so.
        self.assertIn('allowlist', p.address_help)
        for word in ('LogsQL', 'PromQL', 'time range'):
            self.assertIn(word, p.guide)

    def test_sentry_uses_its_own_bearer_scheme(self):
        # Sentry's docs: `Authorization: Sentry-Bearer <token>`; plain Bearer is their OAuth.
        self.assertEqual(sentry.PRESET.token_header, 'Authorization')
        self.assertEqual(sentry.PRESET.token_prefix, 'Sentry-Bearer ')
        self.assertEqual(sentry.PRESET.url, 'https://mcp.sentry.dev/mcp')


if __name__ == '__main__':
    unittest.main()
