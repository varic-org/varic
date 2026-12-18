"""`install_host_agent.sh` lets sysbox-fs mount under /var/lib/sysboxfs where Ubuntu 25.04+'s
fusermount3 AppArmor profile would deny it (seen on Ubuntu 26.04: "failed to pre-register with
sysbox-fs"), on install and upgrade, without touching what a person added to the override.

Run: python3 -m unittest discover -s infra/scripts/tests -p test_box_sysbox_apparmor.py -v
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

INSTALLER = Path(__file__).resolve().parents[3] / 'infra/scripts/install_host_agent.sh'
RULES = [
    'mount fstype=fuse options=(nosuid,nodev) options in (ro,rw) -> /var/lib/sysboxfs/**/,',
    'umount /var/lib/sysboxfs/**/,',
]


def _function(name):
    match = re.search(rf'^{name}\(\) {{[^\n]*\n.*?^}}\n', INSTALLER.read_text(), re.S | re.M)
    assert match, f'{name} is not in the installer'
    return match.group(0)


class FuseOverride(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.local = self.dir / 'local/fusermount3'
        self.reloads = self.dir / 'reloads'

    def apply(self):
        script = (
            'set -euo pipefail\nSUDO=""; ok() { :; }; bad() { :; }\n'
            f'APPARMOR_DIR={self.dir}\n'
            f'apparmor_parser() {{ echo "$*" >> {self.reloads}; }}\n'
            + _function('sysbox_fuse_apparmor')
            + 'sysbox_fuse_apparmor\n'
        )
        done = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def reload_count(self):
        return len(self.reloads.read_text().splitlines()) if self.reloads.exists() else 0

    def test_no_fusermount3_profile_means_nothing_to_do(self):
        self.apply()
        self.assertFalse(self.local.exists())
        self.assertEqual(self.reload_count(), 0)

    def test_writes_the_rules_reloads_once_and_a_rerun_is_a_no_op(self):
        (self.dir / 'fusermount3').write_text('profile fusermount3 {}\n')
        self.apply()
        self.assertEqual(self.local.read_text().splitlines(), RULES)
        self.assertEqual(self.reloads.read_text(), f'-r {self.dir}/fusermount3\n')
        self.apply()
        self.assertEqual(self.local.read_text().splitlines(), RULES)
        self.assertEqual(self.reload_count(), 1)

    def test_a_persons_lines_are_kept_and_only_the_missing_rule_added(self):
        (self.dir / 'fusermount3').write_text('profile fusermount3 {}\n')
        self.local.parent.mkdir()
        self.local.write_text(f'# mine\n{RULES[0]}\nmount -> /srv/x/,')  # no final newline
        self.apply()
        self.assertEqual(
            self.local.read_text().splitlines(), ['# mine', RULES[0], 'mount -> /srv/x/,', RULES[1]]
        )
        self.assertEqual(self.reload_count(), 1)


class WhereItRuns(unittest.TestCase):
    def test_it_runs_once_before_either_early_return_and_install_and_upgrade_reach_it(self):
        body = _function('setupbox_sysbox')
        self.assertEqual(body.count('sysbox_fuse_apparmor'), 1)
        self.assertLess(body.index('sysbox_fuse_apparmor'), body.index('docker info'))
        self.assertNotIn('docker', _function('sysbox_fuse_apparmor'))  # never a restart
        text = INSTALLER.read_text()
        for verb in ('install', 'upgrade'):
            line = re.search(rf'^\s*{verb}\)(.*);;$', text, re.M)
            self.assertIn('phase_setupbox', line.group(1), verb)


class ABusyBoxStillGetsTheOverride(unittest.TestCase):
    """Containers running and Sysbox not at the pinned version: the install is skipped (it
    restarts Docker), the AppArmor override is not (it never does)."""

    def run_phase(self, docker_ps, sysbox_listed):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'log'
            runtimes = 'runc sysbox-runc' if sysbox_listed else 'runc'
            script = (
                'set -euo pipefail\nSUDO=""; SYSBOX_VERSION=0.6.7\n'
                f'ok() {{ echo "ok $*" >> {log}; }}; warn() {{ echo "warn $*" >> {log}; }}\n'
                f'sysbox_fuse_apparmor() {{ echo apparmor >> {log}; }}\n'
                f'docker() {{ case "$1" in info) echo "{runtimes}";; ps) echo "{docker_ps}";; esac; }}\n'
                'dpkg-query() { echo 0.6.7; }; apt-get() { :; }\n'
                + _function('setupbox_sysbox')
                + 'setupbox_sysbox AMD64\n'
            )
            done = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return log.read_text().splitlines()

    def test_running_containers_skip_the_install_but_not_the_override(self):
        said = self.run_phase('abc123', sysbox_listed=False)
        self.assertEqual(said[0], 'apparmor')
        self.assertTrue(said[1].startswith('warn Sysbox is not installed'), said)

    def test_sysbox_already_there_gets_it_too(self):
        self.assertEqual(self.run_phase('', sysbox_listed=True)[0], 'apparmor')


if __name__ == '__main__':
    unittest.main()
