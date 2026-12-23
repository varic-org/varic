"""The agent's memory cap is read at install and upgrade, and an explicit choice is kept.

Run: python3 -m unittest discover -s infra/scripts/tests -p test_box_memory_sizing.py -v
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALLER = ROOT / 'infra/scripts/install_host_agent.sh'


def _function(name: str) -> str:
    text = INSTALLER.read_text()
    match = re.search(rf'^{name}\(\) {{\n.*?^}}\n', text, re.S | re.M) or re.search(
        rf'^{name}\(\) ?{{ .*}}\n', text, re.M
    )
    assert match, f'{name} is not in the installer'
    return match.group(0)


FUNCTIONS = (
    'bad',
    'stored',
    'memory_settings',
    'keep_memory_settings',
)


def _sh(body: str, env_file: str, **env) -> subprocess.CompletedProcess:
    """Run `body` after the installer's own memory functions, as root (SUDO empty)."""
    script = (
        f'set -euo pipefail\nSUDO=""; ENV_FILE={env_file}\n'
        + ''.join(re.findall(r'^\w+_SIZE_RE=.*\n', INSTALLER.read_text(), re.M))
        + ''.join(_function(name) for name in FUNCTIONS)
        + body
    )
    return subprocess.run(
        ['bash', '-c', script],
        capture_output=True,
        text=True,
        env={'PATH': '/usr/bin:/bin', **env},
    )


class AgentCapTest(unittest.TestCase):
    def _cap(self, stored: str = '', **env) -> subprocess.CompletedProcess:
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as fh:
            fh.write(stored)
            fh.flush()
            return _sh('memory_settings; echo "reached $MEMORY_MAX"\n', fh.name, **env)

    def test_it_is_3g_unless_chosen(self):
        self.assertIn('reached 3G', self._cap().stdout)

    def test_the_env_var_wins_over_the_stored_choice(self):
        stored = 'VARIC_HOST_MEMORY_MAX=2G\n'
        self.assertIn('reached 2G', self._cap(stored).stdout)
        self.assertIn('reached 25%', self._cap(stored, VARIC_HOST_MEMORY_MAX='25%').stdout)

    def test_a_size_systemd_cannot_read_stops_the_install_with_a_sentence(self):
        for bad in ('8GB', 'lots'):
            done = self._cap(VARIC_HOST_MEMORY_MAX=bad)
            self.assertNotEqual(done.returncode, 0, bad)
            self.assertNotIn('reached', done.stdout, bad)
            self.assertIn(f'VARIC_HOST_MEMORY_MAX={bad}', done.stdout, bad)
            self.assertIn('memory size', done.stdout, bad)


class KeptAcrossUpgradeTest(unittest.TestCase):
    def test_an_explicit_choice_on_install_is_kept_by_a_plain_upgrade(self):
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
            env.write('VARIC_URL=https://x\nVARIC_HOST_MEMORY_MAX=4G\n')
            env.flush()
            done = _sh(
                'memory_settings; keep_memory_settings\n', env.name, VARIC_HOST_MEMORY_MAX='2G'
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            with open(env.name) as fh:
                kept = fh.read().splitlines()
        self.assertEqual(kept, ['VARIC_URL=https://x', 'VARIC_HOST_MEMORY_MAX=2G'])

    def test_nothing_chosen_writes_nothing(self):
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
            env.write('VARIC_URL=https://x\n')
            env.flush()
            _sh('memory_settings; keep_memory_settings\n', env.name)
            with open(env.name) as fh:
                self.assertEqual(fh.read(), 'VARIC_URL=https://x\n')

    def test_the_unit_phase_reads_the_setting_and_keeps_it(self):
        unit = _function('phase_unit')
        self.assertIn('memory_settings', unit)
        self.assertIn('keep_memory_settings', unit)


if __name__ == '__main__':
    unittest.main()
