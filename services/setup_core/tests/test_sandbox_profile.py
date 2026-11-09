"""The laptop sandbox's profile (R439): writes only in the project, temp dirs and caches; no read
or write of credential folders; Homebrew's prefix only for `brew`. Verdict-only: this reads the
profile text and never runs it.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_sandbox_profile -v
"""

import os
import unittest
from unittest import mock

from setup_core import sandbox

ROOT = '/work/app'
HOME = '/home/tester'
#: What the profile names: resolved (on a Mac, /home is itself a link).
REAL = os.path.realpath(HOME)


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.text = sandbox.profile(ROOT, HOME, '/var/folders/ab/xyz/T/')

    def test_it_allows_by_default_and_denies_writes_outside_the_allowed_places(self):
        self.assertTrue(self.text.startswith('(version 1)\n(allow default)\n'))
        self.assertIn('(deny file-write*\n  (require-not (require-any', self.text)
        for place in (ROOT, '/dev', f'{REAL}/.npm', f'{REAL}/Library/Caches'):
            self.assertIn(f'(subpath "{place}")', self.text)
        # This run's own temp dir, exactly -- never the per-user folder around it.
        self.assertIn('/var/folders/ab/xyz/T"', self.text.replace('/private', ''))
        self.assertNotIn('/var/folders/ab/xyz"', self.text.replace('/private', ''))

    def test_credential_folders_are_neither_read_nor_written_and_that_rule_comes_last(self):
        deny = self.text.index('(deny file-read* file-read-data file-write*')
        self.assertGreater(deny, self.text.index('(deny file-write*'))
        for secret in sandbox.SECRETS:
            self.assertIn(f'(subpath "{os.path.join(REAL, secret)}")', self.text[deny:])

    def test_homebrew_only_for_brew(self):
        with mock.patch.object(sandbox, '_brew_prefix', return_value='/opt/homebrew'):
            self.assertNotIn('/opt/homebrew', sandbox.profile(ROOT, HOME))
            self.assertIn('(subpath "/opt/homebrew")', sandbox.profile(ROOT, HOME, brew=True))

    def test_a_quote_in_a_path_cannot_break_out_of_its_string(self):
        text = sandbox.profile('/work/a"b) (allow file-write*', HOME)
        self.assertIn('"/work/a\\"b) (allow file-write*"', text)

    def test_where_there_is_no_sandbox_the_command_is_unchanged(self):
        with mock.patch.object(sandbox, 'available', return_value=False):
            self.assertEqual(sandbox.wrap(['ls'], ROOT, {'HOME': HOME}), ['ls'])
        with mock.patch.object(sandbox, 'available', return_value=True):
            wrapped = sandbox.wrap(['ls'], ROOT, {'HOME': HOME})
        self.assertEqual(wrapped[:2], ['sandbox-exec', '-p'])
        self.assertEqual(wrapped[-1], 'ls')


class DenialIsNamedTest(unittest.TestCase):
    def test_a_refused_write_is_said_as_the_sandbox_with_its_path(self):
        from setup_core.diagnose import diagnose

        out = "npm ERR! Error: EPERM: operation not permitted, open '/opt/shared/x.lock'\n"
        d = diagnose(['npm', 'ci'], 1, out, lambda a: '', sandboxed=True)
        self.assertEqual(
            d['message'],
            "Setup's sandbox blocked writing /opt/shared/x.lock outside the project.",
        )
        self.assertIn('do not retry', d['action'])
        self.assertIsNone(diagnose(['npm', 'ci'], 1, out, lambda a: '', sandboxed=False))


if __name__ == '__main__':
    unittest.main()
