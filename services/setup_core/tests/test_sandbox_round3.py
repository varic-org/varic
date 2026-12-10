"""Sandbox round 3 (R439), verdict-only: the toolchains on PATH stay readable wherever they
live; a denial says whether it was a read or a write; version-manager install folders are
writable only for the installer itself; a bind of a project folder is named on the card.
Nothing here runs a command (it only makes temp files to resolve).

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_sandbox_round3 -v
"""

import os
import shutil
import tempfile
import unittest
import unittest.mock

from setup_core import sandbox
from setup_core.ask_copy import permission_question
from setup_core.diagnose import diagnose

ROOT = '/work/app'


class ToolchainsTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        base = os.path.join(self.home, 'Documents', 'pythons', '3.13', 'bin')
        self.venv = os.path.join(self.home, 'Documents', 'proj', '.venv')
        os.makedirs(base)
        os.makedirs(os.path.join(self.venv, 'bin'))
        with open(os.path.join(self.venv, 'pyvenv.cfg'), 'w') as fh:
            fh.write(f'home = {base}\nversion = 3.13.4\n')
        self.node = os.path.join(self.home, 'Downloads', 'node-v20', 'bin')
        os.makedirs(self.node)
        self.path = ':'.join([os.path.join(self.venv, 'bin'), self.node, '/usr/bin'])

    def test_a_venv_its_base_interpreter_and_a_node_install_are_readable(self):
        dirs = sandbox.toolchains(self.path)
        real = os.path.realpath
        for want in (
            real(self.venv),
            real(os.path.join(self.home, 'Documents', 'pythons', '3.13')),
            real(os.path.dirname(self.node)),
        ):
            self.assertIn(want, dirs)
        text = sandbox.profile(ROOT, self.home, path=self.path)
        back = text[text.index('(allow file-read-data') :]
        self.assertIn(f'(subpath "{real(self.venv)}")', back)
        self.assertNotIn(f'(subpath "{real(os.path.join(self.home, "Documents"))}")', back)
        self.assertNotIn('(subpath "/")', back)
        self.assertNotIn('(subpath "/usr")', back)


class DenialKindTest(unittest.TestCase):
    def test_a_read_and_a_write_are_told_apart(self):
        read = diagnose(
            ['cat', '/Users/me/Documents/notes.txt'],
            1,
            'cat: /Users/me/Documents/notes.txt: Operation not permitted\n',
            lambda a: '',
            sandboxed=True,
        )
        self.assertEqual(
            read['message'],
            "Setup's sandbox blocked reading /Users/me/Documents/notes.txt (a private folder).",
        )
        wrote = diagnose(
            ['touch', '/opt/shared/x'],
            1,
            'touch: /opt/shared/x: Operation not permitted\n',
            lambda a: '',
            sandboxed=True,
        )
        self.assertEqual(
            wrote['message'],
            "Setup's sandbox blocked writing /opt/shared/x outside the project.",
        )


class RuntimeStoreTest(unittest.TestCase):
    """R743 §7: Varic's store is readable and runnable by every command and writable by none.
    The version managers' own folders are writable by nothing: installing a runtime is never
    a command's to do, so the installer exception (and its RUNTIME_DIRS) is gone."""

    HOME = '/home/tester'
    STORE = '/home/tester/Library/Application Support/varic-runtimes'

    def test_no_installer_gets_a_version_folder(self):
        real = os.path.realpath(self.HOME)
        self.assertFalse(hasattr(sandbox, 'RUNTIME_DIRS'))
        self.assertFalse(hasattr(sandbox, 'RUNTIME_INSTALLERS'))
        with unittest.mock.patch.object(sandbox, 'available', return_value=True):
            for argv in (['pyenv', 'install', '3.12'], ['mise', 'install'], ['nvm', 'install']):
                text = sandbox.wrap(argv, ROOT, {'HOME': self.HOME})[2]
                self.assertNotIn(f'{real}/.pyenv/versions', text)
                self.assertNotIn(f'{real}/.nvm/versions', text)

    def test_the_store_is_read_and_its_write_deny_is_the_last_rule(self):
        real = os.path.realpath(self.STORE)
        env = {'HOME': self.HOME, 'VARIC_RUNTIME_STORE': self.STORE}
        with unittest.mock.patch.object(sandbox, 'available', return_value=True):
            for program in ('python', 'brew', 'docker'):
                text = sandbox.wrap([program], ROOT, env, logins=('npm', 'docker'))[2]
                rules = text.strip().split('\n(')
                self.assertEqual(rules[-1], f'deny file-write*\n    (subpath "{real}"))', program)
                reads = text[text.index('(allow file-read-data') :]
                self.assertIn(f'(subpath "{real}")', reads.split(')\n(')[0])
                self.assertNotIn(real, text[: text.index('(deny file-read-data')])

    def test_no_store_named_means_no_store_rule(self):
        self.assertNotIn('varic-runtimes', sandbox.profile(ROOT, self.HOME, ''))


class WrapperCachesTest(unittest.TestCase):
    """Fix round F4: `./mvnw` and `./gradlew` unpack their dists under ~/.m2/wrapper and
    ~/.gradle/wrapper. uv's cache (~/.cache/uv) stays writable; its managed Pythons
    (~/.local/share/uv) do not, so a `uv python` download is denied by the sandbox too."""

    HOME = '/home/tester'

    def test_build_wrappers_write_their_dists_and_uv_never_its_pythons(self):
        places = sandbox.writable(ROOT, self.HOME, '')
        real = os.path.realpath(self.HOME)
        for rel in ('.m2/wrapper', '.gradle/wrapper', '.m2/repository', '.cache'):
            self.assertIn(f'{real}/{rel}', places, rel)
        self.assertFalse(any(p.startswith(f'{real}/.local/share/uv') for p in places))


class ProjectBindCardTest(unittest.TestCase):
    def test_a_project_folder_bind_is_named(self):
        self.assertEqual(
            permission_question(['docker', 'run', '-v', './data:/d', 'postgres']),
            'Start containers with docker on this Mac, with the project’s `data` folder mounted?',
        )
        self.assertEqual(
            permission_question(['docker', 'run', '-v', '.:/app', 'node']),
            'Start containers with docker on this Mac, with the project folder mounted?',
        )


if __name__ == '__main__':
    unittest.main()
