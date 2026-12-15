"""`install_host_agent.sh --private-allow` / `--public-ip` write host.env on install AND upgrade
(R797).

Run: python3 -m unittest discover -s infra/scripts/tests -p test_box_private_allow.py -v
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[3] / 'infra/scripts/install_host_agent.sh'


def _function(name):
    match = re.search(rf'^{name}\(\) {{\n.*?^}}\n', INSTALLER.read_text(), re.S | re.M)
    assert match, f'{name} is not in the installer'
    return match.group(0)


def _keep(env_file, **flags):
    script = (
        'set -euo pipefail\nSUDO=""; ok() { :; }; warn() { :; }\n'
        f'ENV_FILE={env_file}; EGRESS_UNIT=/nonexistent\n'
        'PRIVATE_ALLOW=""; PRIVATE_ALLOW_SET=0; PUBLIC_IP=""; PUBLIC_IP_SET=0\n'
        + ''.join(f'{k}="{v}"; {k}_SET=1\n' for k, v in flags.items())
        + _function('set_env_line')
        + _function('keep_network_settings')
        + 'keep_network_settings\n'
    )
    done = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return Path(env_file).read_text().splitlines()


class WrittenKeptAndRemoved(unittest.TestCase):
    def test_given_written_not_given_kept_empty_removed(self):
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
            env.write('VARIC_URL=https://x\nVARIC_PRIVATE_ALLOW=10.0.0.0/8\n')
            env.flush()
            self.assertEqual(
                _keep(env.name, PRIVATE_ALLOW='10.20.0.0/16,100.64.0.0/10'),
                ['VARIC_URL=https://x', 'VARIC_PRIVATE_ALLOW=10.20.0.0/16,100.64.0.0/10'],
            )
            self.assertEqual(len(_keep(env.name)), 2)
            self.assertEqual(_keep(env.name, PRIVATE_ALLOW=''), ['VARIC_URL=https://x'])

    def test_the_public_ip_is_written_and_removed_beside_the_list(self):
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
            env.write('VARIC_URL=https://x\nVARIC_PRIVATE_ALLOW=10.0.0.0/8\n')
            env.flush()
            self.assertEqual(
                _keep(env.name, PUBLIC_IP='93.184.216.34'),
                [
                    'VARIC_URL=https://x',
                    'VARIC_PRIVATE_ALLOW=10.0.0.0/8',
                    'VARIC_PUBLIC_IP=93.184.216.34',
                ],
            )
            self.assertEqual(len(_keep(env.name, PRIVATE_ALLOW='10.20.0.0/16')), 3)
            self.assertNotIn('VARIC_PUBLIC_IP=93.184.216.34', _keep(env.name, PUBLIC_IP=''))

    def test_install_and_upgrade_both_reach_it_and_re_apply_the_cage_firewall(self):
        self.assertIn('keep_network_settings', _function('phase_unit'))
        self.assertIn('systemctl restart varic-cage-egress', _function('keep_network_settings'))
        text = INSTALLER.read_text()
        for verb in ('install', 'upgrade'):
            line = re.search(rf'^\s*{verb}\)(.*);;$', text, re.M)
            self.assertIn('phase_unit', line.group(1), verb)


if __name__ == '__main__':
    unittest.main()
