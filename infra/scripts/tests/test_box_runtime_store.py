"""`install_host_agent.sh verify` checks the runtime store the way the setup needs it (L1): the
mise at its pinned sha256, the store folder owned by the agent, and the unit's Environment=
lines that point the agent at both. The installer's own function runs here in bash.

Run: python -m unittest discover -s infra/scripts/tests -p test_box_runtime_store.py
"""

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = (ROOT / 'infra/scripts/install_host_agent.sh').read_text()
FUNCTIONS = SCRIPT[: SCRIPT.rindex('case "$CMD" in')]


@unittest.skipUnless(shutil.which('bash') and os.name != 'nt', 'needs a POSIX bash')
class VerifyRuntimeStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / 'bin').mkdir()
        for name, text in (('uname', 'echo aarch64'), ('stat', 'echo varic-host')):
            (self.tmp / 'bin' / name).write_text(f'#!/bin/sh\n{text}\n')
            (self.tmp / 'bin' / name).chmod(0o755)
        (self.tmp / 'lib.sh').write_text(FUNCTIONS)
        shutil.copy(ROOT / 'infra/scripts/cli_versions.env', self.tmp / 'cli_versions.env')
        (self.tmp / 'mise').mkdir()
        (self.tmp / 'store').mkdir()
        self.mise = self.tmp / 'mise' / 'mise'
        self.mise.write_bytes(b'mise')
        self.mise.chmod(0o755)
        self.unit = self.tmp / 'unit'
        self.unit.write_text(
            f'Environment=VARIC_RUNTIME_STORE={self.tmp}/store VARIC_MISE_BIN={self.mise} '
            'VARIC_RUNTIME_STORE_MAX_GB=20\n'
        )

    def verify(self, sha=None):
        sha = sha or hashlib.sha256(b'mise').hexdigest()
        script = (f'. {self.tmp}/lib.sh\nSUDO=""\nMISE_DIR={self.tmp}/mise\n'
                  f'RUNTIME_STORE={self.tmp}/store\nUNIT={self.unit}\n'
                  f'MISE_SHA256_LINUX_ARM64={sha}\nverify_runtime_store')  # fmt: skip
        env = {**os.environ, 'PATH': f'{self.tmp}/bin:/usr/bin:/bin'}
        return subprocess.run(['bash', '-c', script], capture_output=True, text=True, env=env)

    def test_a_complete_box_passes(self):
        done = self.verify()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('pinned sha256', done.stdout)
        self.assertIn('the unit points the agent at the store and mise', done.stdout)

    def test_a_mise_that_is_not_the_pin_fails(self):
        done = self.verify(sha='0' * 64)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('not the pinned mise', done.stdout)

    def test_a_missing_store_or_unit_line_fails(self):
        shutil.rmtree(self.tmp / 'store')
        self.unit.write_text('Environment=VARIC_PI_BIN=/x\n')
        done = self.verify()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('store', done.stdout)
        self.assertIn('does not set VARIC_RUNTIME_STORE=', done.stdout)
        self.assertIn('does not set VARIC_MISE_BIN=', done.stdout)


if __name__ == '__main__':
    unittest.main()
