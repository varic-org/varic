"""The box runners' memory cap is sized from the box's RAM at install AND upgrade.

A fixed 5G slice OOM-killed a ticket's `npm run build` on a 15G box with 14G free, and
systemd's default OOMPolicy=stop then took the whole runner with it (2026-12-11).

Run: python3 -m unittest discover -s infra/scripts/tests -p test_box_memory_sizing.py -v
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INSTALLER = ROOT / 'infra/scripts/install_host_agent.sh'
UNIT = ROOT / 'infra/deploy/varic-box-runner@.service'
DROPINS = {
    'SLICE_DROPIN': '/etc/systemd/system/varic-box.slice.d',
    'RUNNER_DROPIN': '/etc/systemd/system/varic-box-runner@.service.d',
}
GIB = 1024 * 1024  # kB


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
    'size_mib',
    'memory_settings',
    'keep_memory_settings',
    'box_memory_max',
)


def _sh(body: str, env_file: str, total_kb: int = 15 * GIB, **env) -> subprocess.CompletedProcess:
    """Run `body` after the installer's own memory functions, as root (SUDO empty)."""
    with tempfile.NamedTemporaryFile('w', suffix='meminfo') as fh:
        fh.write(f'MemTotal:       {total_kb} kB\nMemFree:        1 kB\n')
        fh.flush()
        script = (
            f'set -euo pipefail\nSUDO=""; MEMINFO={fh.name}; ENV_FILE={env_file}\n'
            'MEMORY_MAX="${VARIC_HOST_MEMORY_MAX:-3G}"\n'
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


def box_memory_max(total_kb: int, agent: str = '', override: str = '', stored: str = '') -> str:
    with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
        env.write(stored)
        env.flush()
        given = {'VARIC_HOST_MEMORY_MAX': agent, 'VARIC_BOX_MEMORY_MAX': override}
        done = _sh(
            'memory_settings; box_memory_max\n',
            env.name,
            total_kb,
            **{k: v for k, v in given.items() if v},
        )
        if done.returncode:
            raise AssertionError(done.stdout + done.stderr)
        return done.stdout.strip()


class SizedFromTheBoxTest(unittest.TestCase):
    def test_a_big_box_gives_its_runners_what_the_agent_and_a_reserve_leave(self):
        # 15G - 3G agent - 2G reserve (1/8 of RAM, at least 1G).
        self.assertEqual(box_memory_max(15 * GIB), f'{15 * 1024 - 3 * 1024 - 15 * 1024 // 8}M')
        self.assertEqual(box_memory_max(64 * GIB), f'{64 * 1024 - 3 * 1024 - 8 * 1024}M')

    def test_a_small_box_keeps_the_old_5g_floor_but_never_more_than_it_has(self):
        self.assertEqual(box_memory_max(8 * GIB), '5120M')
        self.assertEqual(box_memory_max(4 * GIB), f'{3 * 1024}M')

    def test_a_box_under_a_gigabyte_still_gets_a_positive_cap(self):
        self.assertEqual(box_memory_max(768 * 1024), '512M')

    def test_the_agent_cap_in_any_unit_counts_too(self):
        self.assertEqual(box_memory_max(32 * GIB, agent='2048M'), f'{32 * 1024 - 2048 - 4096}M')
        # A decimal used to abort the install under set -e.
        self.assertEqual(box_memory_max(16 * GIB, agent='1.5G'), f'{16 * 1024 - 1536 - 2048}M')
        self.assertEqual(box_memory_max(16 * GIB, agent='25%'), f'{16 * 1024 - 4096 - 2048}M')

    def test_an_override_wins_verbatim(self):
        self.assertEqual(box_memory_max(15 * GIB, override='7G'), '7G')
        self.assertEqual(box_memory_max(15 * GIB, override='1.5T'), '1.5T')
        self.assertEqual(box_memory_max(15 * GIB, override='infinity'), 'infinity')

    def test_a_size_systemd_cannot_read_stops_the_install_with_a_sentence(self):
        for key, bad in (
            ('VARIC_BOX_MEMORY_MAX', '8GB'),
            ('VARIC_BOX_MEMORY_MAX', 'lots'),
            ('VARIC_HOST_MEMORY_MAX', '3 G'),
        ):
            with tempfile.NamedTemporaryFile('w') as env:
                done = _sh('memory_settings; echo reached\n', env.name, **{key: bad})
            self.assertNotEqual(done.returncode, 0, bad)
            self.assertNotIn('reached', done.stdout, bad)
            self.assertIn(f'{key}={bad}', done.stdout, bad)
            self.assertIn('memory size', done.stdout, bad)


class KeptAcrossUpgradeTest(unittest.TestCase):
    def test_an_explicit_choice_on_install_is_kept_by_a_plain_upgrade(self):
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
            env.write('VARIC_URL=https://x\nVARIC_BOX_MEMORY_MAX=4G\n')
            env.flush()
            done = _sh(
                'memory_settings; keep_memory_settings\n',
                env.name,
                VARIC_BOX_MEMORY_MAX='9G',
                VARIC_HOST_MEMORY_MAX='2G',
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            with open(env.name) as fh:
                kept = fh.read().splitlines()
        self.assertEqual(
            kept,
            ['VARIC_URL=https://x', 'VARIC_HOST_MEMORY_MAX=2G', 'VARIC_BOX_MEMORY_MAX=9G'],
        )
        # The upgrade, with no env var: the stored values.
        stored = 'VARIC_HOST_MEMORY_MAX=2G\nVARIC_BOX_MEMORY_MAX=9G\n'
        self.assertEqual(box_memory_max(15 * GIB, stored=stored), '9G')
        self.assertEqual(
            box_memory_max(16 * GIB, stored='VARIC_HOST_MEMORY_MAX=2G\n'),
            f'{16 * 1024 - 2048 - 2048}M',
        )

    def test_nothing_chosen_writes_nothing(self):
        with tempfile.NamedTemporaryFile('w', suffix='host.env') as env:
            env.write('VARIC_URL=https://x\n')
            env.flush()
            _sh('memory_settings; keep_memory_settings\n', env.name)
            with open(env.name) as fh:
                self.assertEqual(fh.read(), 'VARIC_URL=https://x\n')

    def test_both_phases_read_the_settings_and_the_unit_phase_keeps_them(self):
        self.assertIn('memory_settings', _function('phase_boxrunner'))
        unit = _function('phase_unit')
        self.assertIn('memory_settings', unit)
        self.assertIn('keep_memory_settings', unit)


class WrittenOnInstallAndUpgradeTest(unittest.TestCase):
    def test_both_drop_ins_are_written_by_phase_boxrunner(self):
        body = _function('phase_boxrunner')
        self.assertIn('box_memory_max', body)
        for name, path in DROPINS.items():
            self.assertIn(f'{name}="{path}"', INSTALLER.read_text())
            self.assertIn(f'"${name}/memory.conf"', body)
        self.assertIn('[Slice]', body)
        self.assertIn('[Service]', body)

    def test_install_and_upgrade_both_run_it(self):
        text = INSTALLER.read_text()
        for verb in ('install', 'upgrade'):
            line = re.search(rf'^\s*{verb}\)(.*);;$', text, re.M)
            self.assertIsNotNone(line, verb)
            self.assertIn('phase_boxrunner', line.group(1), verb)

    def test_verify_checks_the_drop_ins(self):
        verify = _function('phase_verify')
        for name in DROPINS:
            self.assertIn(f'"${name}/memory.conf"', verify)


class OneOomDoesNotStopTheRunnerTest(unittest.TestCase):
    def test_a_killed_child_leaves_the_runner_running(self):
        lines = [ln.strip() for ln in UNIT.read_text().splitlines()]
        self.assertIn('OOMPolicy=continue', lines)


if __name__ == '__main__':
    unittest.main()
