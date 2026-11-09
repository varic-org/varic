"""The install command, run a second time on a server its first run already linked.

The first run spends the single-use command at the link step. If anything after that fails
(2026-10-10: the agent's wheel missed a dependency), the server holds a box token and a broken
install, and running the same command again was refused as "already used" before it reached
the installer that would have repaired it.

The real script runs here against a stand-in `curl` and a stand-in agent bundle whose
installer only records how it was called. Nothing is installed and nothing outside a
temporary directory is written.
"""

import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / 'services/backend/devtools/box_install.sh'
URL = 'https://varic.example'

CURL = """#!/bin/sh
# -o FILE is the bundle download; anything else is the enroll call.
while [ "$#" -gt 0 ]; do
  case "$1" in -o) cp "$STUB_BUNDLE" "$2"; exit 0 ;; esac
  shift
done
printf '%s\\n%s' "$STUB_ENROLL_BODY" "$STUB_ENROLL_CODE"
"""
INSTALLER = '#!/bin/bash\nprintf \'%s\\n\' "$*" > "$STUB_RECORD"\n'
USED = (
    '{"detail": "This install command was already used. Get a new command and run that one.",'
    ' "code": "used"}'
)
EXPIRED = '{"detail": "This install command expired (they last 24 hours).", "code": "expired"}'
LINKED = '{"token": "vbh_boxtoken", "box_name": "web-03", "host_protocol": 1}'


class BoxInstallRerunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        stubs = self.tmp / 'bin'
        stubs.mkdir()
        for name, body in (
            ('curl', CURL),
            ('id', '#!/bin/sh\necho 0\n'),
            ('uname', '#!/bin/sh\necho Linux\n'),
        ):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        src = self.tmp / 'src/infra/scripts'
        src.mkdir(parents=True)
        (src / 'install_host_agent.sh').write_text(INSTALLER)
        self.bundle = self.tmp / 'agent.tar.gz'
        with tarfile.open(self.bundle, 'w:gz') as tar:
            tar.add(self.tmp / 'src/infra', arcname='infra')
        self.record = self.tmp / 'installer-args'
        self.host_env = self.tmp / 'host.env'

    def _run(self, body, code):
        env = {
            'PATH': f'{self.tmp / "bin"}:{os.environ["PATH"]}',
            'HOME': str(self.tmp),
            'STUB_BUNDLE': str(self.bundle),
            'STUB_ENROLL_BODY': body,
            'STUB_ENROLL_CODE': code,
            'STUB_RECORD': str(self.record),
            'VARIC_HOST_ENV_FILE': str(self.host_env),
        }
        return subprocess.run(
            ['sh', str(SCRIPT), '--token', 'vbx_spent', '--url', URL],
            env=env,
            cwd=self.tmp,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def _link(self, url=URL, token='vbh_boxtoken'):
        self.host_env.write_text(f'VARIC_URL={url}\nVARIC_HOST_TOKEN={token}\n')

    def test_a_first_run_links_and_installs_with_the_box_token(self):
        r = self._run(LINKED, '200')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            self.record.read_text().strip(),
            f'install --url {URL} --token vbh_boxtoken --name web-03',
        )

    def test_a_second_run_on_a_linked_server_finishes_the_install(self):
        self._link()
        r = self._run(USED, '409')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('already linked', r.stdout)
        # No --token: the installer keeps the link the first run wrote.
        self.assertEqual(self.record.read_text().strip(), 'install')

    def test_a_spent_command_on_a_server_never_linked_is_refused(self):
        r = self._run(USED, '409')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('already used', r.stderr)
        self.assertFalse(self.record.exists(), 'nothing was installed')

    def test_a_spent_command_does_not_repair_a_server_linked_elsewhere(self):
        self._link(url='https://other.example')
        r = self._run(USED, '409')
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.record.exists(), 'nothing was installed')

    def test_a_link_with_no_box_token_is_not_a_link(self):
        self._link(token='')
        r = self._run(USED, '409')
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.record.exists(), 'nothing was installed')

    def test_an_expired_command_is_refused_even_on_a_linked_server(self):
        self._link()
        r = self._run(EXPIRED, '409')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('expired', r.stderr)
        self.assertFalse(self.record.exists(), 'nothing was installed')


if __name__ == '__main__':
    unittest.main()
