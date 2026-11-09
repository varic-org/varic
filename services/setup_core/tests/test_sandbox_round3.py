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


class RuntimeInstallTest(unittest.TestCase):
    def test_version_folders_are_writable_only_for_the_installer(self):
        home = '/home/tester'
        real = os.path.realpath(home)
        plain = sandbox.writable(ROOT, home, '')
        self.assertNotIn(f'{real}/.nvm/versions', plain)
        self.assertNotIn(f'{real}/.pyenv/versions', plain)
        installing = sandbox.writable(ROOT, home, '', runtimes=True)
        for place in ('.nvm/versions', '.pyenv/versions', '.rbenv/versions'):
            self.assertIn(f'{real}/{place}', installing)
        env = {'HOME': home}
        with unittest.mock.patch.object(sandbox, 'available', return_value=True):
            self.assertIn(
                '.pyenv/versions', sandbox.wrap(['pyenv', 'install', '3.12'], ROOT, env)[2]
            )
            self.assertNotIn('.pyenv/versions', sandbox.wrap(['python', 'x.py'], ROOT, env)[2])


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
