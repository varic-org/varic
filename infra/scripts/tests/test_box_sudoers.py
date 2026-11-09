"""The box agent's sudoers must parse under classic sudo AND sudo-rs (Ubuntu 25.10+).

sudo-rs rejects wildcards in command arguments ("wildcards are not allowed in command
arguments"), so on a fresh Ubuntu 26.04 `visudo -cf` failed and the installer refused the
file (self-host e2e, 2026-10-02). The rules grant root-owned helpers with no argument spec;
the helpers are the gate (host_agent/tests/test_runner_child.py, test_ref_clone.py).

Run: python3 -m unittest discover -s infra/scripts/tests -p test_box_sudoers.py -v
"""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SUDOERS = ROOT / 'infra/deploy/sudoers.d-varic-host'
INSTALLER = ROOT / 'infra/scripts/install_host_agent.sh'
BIN = '/opt/varic-box/runner/bin'


def rules():
    text = re.sub(r'\\\n', ' ', SUDOERS.read_text())
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith('#')
    ]


class SudoersTest(unittest.TestCase):
    def test_no_wildcard_anywhere_in_a_rule(self):
        self.assertEqual([r for r in rules() if '*' in r or '?' in r or '[' in r], [])

    def test_grants_exactly_the_two_helpers(self):
        self.assertEqual(
            rules(),
            [
                f'varic-host ALL=(root) NOPASSWD: {BIN}/varic-box-unit',
                f'varic-host ALL=(varic-runner) NOPASSWD: {BIN}/varic-box-purge',
            ],
        )

    @unittest.skipUnless(shutil.which('visudo'), 'no visudo here')
    def test_visudo_parses_it(self):
        done = subprocess.run(['visudo', '-cf', str(SUDOERS)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class InstallerTest(unittest.TestCase):
    def test_lays_down_both_helpers_root_owned(self):
        src = INSTALLER.read_text()
        for name, script in (
            ('varic-box-unit', 'varic_box_unit'),
            ('varic-box-purge', 'varic_box_purge'),
        ):
            self.assertIn(
                f'$SUDO install -m 755 -o root -g root "$_SRC/services/host_agent/{script}.sh" '
                f'"$RUNNER_ROOT/bin/{name}"',
                src,
            )

    def test_helpers_land_before_sudoers_and_the_agent_restarts_last(self):
        """An upgrade swaps agent, helper and sudoers in one run: the new sudoers must never
        name a helper that is not there, and the agent restarts only once both are."""
        for line in INSTALLER.read_text().splitlines():
            if re.match(r'\s*(install|upgrade)\)', line):
                phases = re.findall(r'phase_\w+', line)
                self.assertLess(phases.index('phase_runner'), phases.index('phase_boxrunner'), line)
                self.assertLess(phases.index('phase_boxrunner'), phases.index('phase_unit'), line)


if __name__ == '__main__':
    unittest.main()
