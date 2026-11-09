"""The ONE executing sandbox test (R439): with HOME a temp dir, a sandboxed command cannot write
outside the project or read a credential folder, and can write inside the project. Every path
here is under a temp dir this test made. macOS only.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_sandbox_exec -v
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest

from setup_core import sandbox
from setup_core.diagnose import diagnose
from setup_engine.home_harness import isolate_home
from setup_engine.local import LocalMachine


@unittest.skipUnless(sandbox.available(), 'no sandbox-exec (not macOS)')
class SandboxHoldsTest(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.root = tempfile.mkdtemp(dir=self.home)
        self.machine = LocalMachine(self.root)
        self.assertTrue(self.machine.sandboxed)

    def run_(self, argv):
        return self.machine.run(argv, cwd=self.root, timeout_s=20)

    def test_a_write_outside_the_project_is_refused_and_inside_is_fine(self):
        outside = os.path.join(self.home, 'outside')
        with open(os.path.join(self.root, 'package.json'), 'w') as fh:
            fh.write('{}')
        refused = self.run_(['touch', outside])
        self.assertNotEqual(refused['exit_code'], 0)
        self.assertIn(sandbox.DENIED, refused['output'])
        self.assertFalse(os.path.exists(outside))
        done = self.run_(['touch', 'inside'])
        self.assertEqual(done['exit_code'], 0, done)
        self.assertTrue(os.path.exists(os.path.join(self.root, 'inside')))
        d = diagnose(
            ['touch', outside],
            refused['exit_code'],
            refused['output'],
            lambda a: '',
            sandboxed=True,
        )
        self.assertEqual(d['cls'], 'sandbox')
        self.assertIn("Setup's sandbox blocked writing", d['message'])
        self.assertIn('outside', d['message'])

    def test_a_credential_folder_cannot_be_read(self):
        secret = os.path.join(self.home, '.ssh', 'zz-canary')
        os.makedirs(os.path.dirname(secret))
        with open(secret, 'w') as fh:
            fh.write('canary\n')
        read = self.run_(['cat', secret])
        self.assertNotEqual(read['exit_code'], 0)
        self.assertNotIn('canary', read['output'].replace('zz-canary', ''))
        self.assertTrue(os.path.exists(secret))

    def in_home(self, rel, content=None):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if content is not None:
            with open(path, 'w') as fh:
                fh.write(content)
        return path

    def test_temp_outside_this_runs_own_dir_is_not_writable(self):
        sibling = tempfile.mkdtemp()  # beside the run's temp dir, never inside it
        self.addCleanup(os.rmdir, sibling)
        canary = os.path.join(sibling, 'zz-canary')
        self.assertNotEqual(self.run_(['touch', canary])['exit_code'], 0)
        self.assertFalse(os.path.exists(canary))
        inside = os.path.join(self.machine.tmp, 'zz-canary')
        self.assertEqual(self.run_(['touch', inside])['exit_code'], 0)
        self.assertEqual(self.machine.env['TMPDIR'], self.machine.tmp)

    def test_launchers_cannot_be_planted_but_installs_land(self):
        with open(os.path.join(self.root, 'package.json'), 'w') as fh:
            fh.write('{}')
        nvm_sh = self.in_home('.nvm/nvm.sh', 'original\n')
        plugin = os.path.join(self.in_home('.docker/cli-plugins/x'), '..', 'docker-zz-canary')
        self.assertNotEqual(self.run_(['cp', 'package.json', nvm_sh])['exit_code'], 0)
        with open(nvm_sh) as fh:
            self.assertEqual(fh.read(), 'original\n')
        self.assertNotEqual(self.run_(['touch', plugin])['exit_code'], 0)
        self.assertFalse(os.path.exists(plugin))
        installed = self.in_home('.nvm/versions/node/v20/zz-canary')
        # An ordinary command may not write a runtime's install folder...
        self.assertNotEqual(self.run_(['touch', installed])['exit_code'], 0)
        self.assertFalse(os.path.exists(installed))
        # ...the installer, which runs only after its yes (or Auto's), may.
        text = sandbox.profile(self.root, self.home, self.machine.tmp, runtimes=True)
        done = subprocess.run(['sandbox-exec', '-p', text, 'touch', installed], capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.exists(installed))

    def test_a_toolchain_on_path_is_readable_where_personal_files_are_not(self):
        venv = self.in_home('Documents/proj/.venv/pyvenv.cfg', 'home = /usr/bin\n')
        os.makedirs(os.path.join(os.path.dirname(venv), 'bin'))
        sibling = self.in_home('Documents/zz-private-canary.txt', 'zz-private\n')
        self.machine.env['PATH'] = os.path.join(os.path.dirname(venv), 'bin') + ':/usr/bin:/bin'
        self.assertEqual(self.run_(['cat', venv])['exit_code'], 0)
        denied = self.run_(['cat', sibling])
        self.assertNotEqual(denied['exit_code'], 0)
        self.assertNotIn('zz-private\n', denied['output'])

    def test_token_files_are_unreadable(self):
        for rel in ('.npmrc', '.config/gcloud/credentials.db'):
            with self.subTest(rel=rel):
                path = self.in_home(rel, 'zz-canary-token\n')
                read = self.run_(['cat', path])
                self.assertNotEqual(read['exit_code'], 0)
                self.assertNotIn('zz-canary-token', read['output'])

    def test_a_granted_npm_login_is_readable_never_writable_and_only_npms(self):
        npmrc = self.in_home('.npmrc', 'zz-canary-token\n')
        pypirc = self.in_home('.pypirc', 'zz-canary-pip\n')
        self.assertNotIn('zz-canary-token', self.run_(['cat', npmrc])['output'])
        self.machine.logins = frozenset({'npm'})
        read = self.run_(['cat', npmrc])
        self.assertEqual(read['exit_code'], 0, read)
        self.assertIn('zz-canary-token', read['output'])
        wrote = self.run_(['sh', '-c', 'echo zz-appended >> "$0"', npmrc])
        self.assertNotEqual(wrote['exit_code'], 0)
        with open(os.path.join(self.root, 'package.json'), 'w') as fh:
            fh.write('{}')
        self.assertNotEqual(self.run_(['cp', 'package.json', npmrc])['exit_code'], 0)
        with open(npmrc) as fh:
            self.assertEqual(fh.read(), 'zz-canary-token\n')
        self.assertNotIn('zz-canary-pip', self.run_(['cat', pypirc])['output'])

    def test_docker_reads_a_login_free_config_until_its_login_is_granted(self):
        self.in_home('.docker/config.json', '{"credsStore": "desktop", "zz": "zz-canary-login"}\n')
        show = ['sh', '-c', 'cat "${DOCKER_CONFIG:-$HOME/.docker}/config.json"']
        read = self.run_(show)
        self.assertEqual(read['exit_code'], 0, read)
        self.assertNotIn('credsStore', read['output'])
        self.assertNotIn('zz-canary-login', read['output'])
        self.machine.logins = frozenset({'docker'})
        self.assertIn('zz-canary-login', self.run_(show)['output'])


if __name__ == '__main__':
    unittest.main()
