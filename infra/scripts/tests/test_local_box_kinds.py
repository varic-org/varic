"""A local box claims the same kinds of work a real box does. `local_box.sh` stands in for
`install_host_agent.sh` on a dev machine, so the work kinds it hands the agent must be the ones
the installer writes into host.env -- without `agents`, every agent turn sent to a local box sat
"Waiting for a free slot on the box" forever (found in the 2026-10-18 workspace-scope e2e).

No network. Run: python -m unittest discover -s infra/scripts/tests -p test_local_box_kinds.py
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
KINDS = re.compile(r'^VARIC_HOST_WORK_KINDS=(\S+)$', re.M)


def kinds(rel: str) -> set:
    found = KINDS.findall((ROOT / rel).read_text())
    assert len(found) == 1, f'{rel} names VARIC_HOST_WORK_KINDS {len(found)} times'
    return set(found[0].split(','))


class LocalBoxKinds(unittest.TestCase):
    def test_local_box_claims_what_an_installed_box_claims(self):
        self.assertEqual(
            kinds('infra/scripts/local_box.sh'), kinds('infra/scripts/install_host_agent.sh')
        )

    def test_agents_are_among_them(self):
        self.assertIn('agents', kinds('infra/scripts/local_box.sh'))


if __name__ == '__main__':
    unittest.main()
