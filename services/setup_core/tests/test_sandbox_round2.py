"""Sandbox round 2 (R439), verdict-only: the profile's write scope is the run's own temp dir,
caches and install folders -- not /tmp, not launcher or rc files; reads of tokens and personal
files are denied; a host bind leads its card; an outside-folder card never recommends yes.
Nothing here runs a command.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_sandbox_round2 -v
"""

import os
import unittest

from setup_core import sandbox
from setup_core.ask_copy import permission_question, recommends
from setup_core.grants import writes_outside

ROOT = '/work/app'
HOME = '/home/tester'
REAL = os.path.realpath(HOME)
TMP = '/work/run-tmp'


def section(text: str, head: str) -> str:
    start = text.index(head)
    return text[start : text.index('\n(', start + 1) if '\n(' in text[start + 1 :] else None]


class WriteScopeTest(unittest.TestCase):
    def setUp(self):
        self.text = sandbox.profile(ROOT, HOME, TMP)
        self.writes = section(self.text, '(deny file-write*\n  (require-not')

    def test_temp_is_this_runs_own_dir_never_all_of_tmp_or_the_user_folder(self):
        self.assertIn(f'(subpath "{os.path.realpath(TMP)}")', self.writes)
        self.assertNotIn('/private/tmp', self.writes)
        self.assertNotIn('/var/folders', self.writes)

    def test_version_managers_only_their_install_folders_and_docker_only_buildx(self):
        self.assertIn(f'(subpath "{REAL}/.docker/buildx")', self.writes)
        installing = sandbox.profile(ROOT, HOME, TMP, runtimes=True)
        for place in ('.nvm/versions', '.pyenv/versions', '.rbenv/versions'):
            self.assertNotIn(f'{REAL}/{place}', self.writes)
            self.assertIn(f'(subpath "{REAL}/{place}")', installing)
        for whole in ('.nvm")', '.pyenv")', '.rbenv")', '.docker")'):
            self.assertNotIn(f'{REAL}/{whole}', self.writes)

    def test_launchers_and_rc_files_are_never_written(self):
        never = section(self.text, '(deny file-write*\n    ')
        for path in (
            '.nvm/nvm.sh',
            '.docker/cli-plugins',
            '.zshrc',
            '.bashrc',
            '.profile',
            '.zprofile',
            '.gitconfig',
            'Library/LaunchAgents',
        ):
            self.assertIn(f'(subpath "{REAL}/{path}")', never)


class ReadScopeTest(unittest.TestCase):
    def setUp(self):
        self.text = sandbox.profile(ROOT, HOME, TMP)

    def test_tokens_and_cloud_credentials_are_unreadable_and_that_rule_is_last(self):
        last = self.text[self.text.rindex('(deny file-read* file-read-data file-write*') :]
        for secret in (
            '.config/gcloud',
            '.azure',
            '.npmrc',
            '.yarnrc',
            '.pypirc',
            '.ssh',
            '.varic',
            '.claude',
        ):
            self.assertIn(f'(subpath "{REAL}/{secret}")', last)

    def test_personal_files_are_unreadable_except_what_toolchains_and_the_project_need(self):
        denied = section(self.text, '(deny file-read-data')
        for place in ('Documents', 'Desktop', 'Downloads', 'Library', '.config'):
            self.assertIn(f'(subpath "{REAL}/{place}")', denied)
        back = section(self.text, '(allow file-read-data')
        for place in (f'{REAL}/Library/Caches', f'{REAL}/Library/Developer', ROOT):
            self.assertIn(f'(subpath "{place}")', back)
        self.assertLess(
            self.text.index('(deny file-read-data'), self.text.index('(allow file-read-data')
        )


class HostBindCardTest(unittest.TestCase):
    def test_every_host_bind_leads_the_card_even_with_a_command(self):
        for argv, src in (
            (['docker', 'run', '-v', '/Users:/u', 'alpine', 'ls', '/u'], '/Users'),
            (['docker', 'run', '--rm', '-v', '/:/h', 'alpine'], '/'),
            (['docker', 'compose', 'run', '-v', '/etc:/e', 'web', 'cat', '/e/hosts'], '/etc'),
        ):
            with self.subTest(argv=argv):
                self.assertTrue(
                    permission_question(argv).startswith(
                        f'Give a container your Mac’s `{src}` — it can read and change everything '
                        'there'
                    ),
                    permission_question(argv),
                )

    def test_home_its_ancestors_and_root_recommend_no(self):
        home = os.path.expanduser('~')
        for src in ('/', '/Users', os.path.dirname(home), home, '~', f'{home}/Documents'):
            with self.subTest(src=src):
                self.assertEqual(recommends(['docker', 'run', '-v', f'{src}:/x', 'alpine']), 'no')


class OutsideFolderTest(unittest.TestCase):
    def test_a_write_outside_the_project_is_named_and_an_outside_card_recommends_no(self):
        self.assertTrue(writes_outside(['cp', '.env', '/work/other/.env'], ROOT))
        self.assertTrue(writes_outside(['tee', '~/x'], ROOT))
        self.assertFalse(writes_outside(['cp', '.env.example', '.env'], ROOT))
        self.assertFalse(writes_outside(['cat', '/etc/hosts'], ROOT))
        self.assertEqual(recommends(['cat', '/etc/hosts'], root=ROOT), 'no')


if __name__ == '__main__':
    unittest.main()
