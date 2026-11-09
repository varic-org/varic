"""The box installer runs as root (`curl … | sudo sh`), where SUDO is empty.

A bare `$SUDO -E cmd` / `$SUDO -u x cmd` then executes `-E` / `-u` as the command. That broke
every fresh box with no node installed (self-host e2e, 2026-10-02). Flags must ride inside
`${SUDO:+…}`. Static check: the failure only shows on a machine nobody tests on.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = [
    ROOT / 'infra/scripts/install_host_agent.sh',
    ROOT / 'services/backend/devtools/box_install.sh',
]
BARE_FLAG = re.compile(r'(?<![{:+])\$SUDO\s+-[A-Za-z]')


class BoxInstallerRunsAsRootTest(unittest.TestCase):
    def test_no_bare_sudo_flag(self):
        hits = []
        for path in SCRIPTS:
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if line.lstrip().startswith('#'):
                    continue
                if BARE_FLAG.search(line):
                    hits.append(f'{path.relative_to(ROOT)}:{n}: {line.strip()}')
        self.assertEqual([], hits, 'as root SUDO is empty — put the flag inside ${SUDO:+$SUDO -X}')


if __name__ == '__main__':
    unittest.main()
