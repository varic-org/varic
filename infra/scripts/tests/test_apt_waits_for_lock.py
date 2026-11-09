"""Installers make apt wait for the dpkg lock before their first apt-get.

A fresh cloud VM runs unattended-upgrades in its first minutes; without this every apt-get
failed at once with exit 100 and the box/server install died (self-host e2e, 2026-10-03).
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = [
    ROOT / 'infra/scripts/install_host_agent.sh',
    ROOT / 'infra/scripts/selfhost/preflight.sh',
]


class AptWaitsForLockTest(unittest.TestCase):
    def test_lock_timeout_is_set_before_the_first_apt_get(self):
        for path in SCRIPTS:
            lines = [ln for ln in path.read_text().splitlines() if not ln.lstrip().startswith('#')]
            first_apt = next(
                i for i, ln in enumerate(lines) if 'apt-get update' in ln or 'apt-get install' in ln
            )
            conf = next(
                (
                    i
                    for i, ln in enumerate(lines)
                    if 'DPkg::Lock::Timeout' in ln and '90varic-lock-wait' in ln
                ),
                None,
            )
            self.assertIsNotNone(conf, f'{path.name}: no apt lock wait')
            self.assertLess(
                conf, first_apt, f'{path.name}: lock wait comes after the first apt-get'
            )


if __name__ == '__main__':
    unittest.main()
