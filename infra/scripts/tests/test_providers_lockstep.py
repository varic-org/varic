"""The app's provider registry (apps/frontend/src/providers/registry_gen.ts) is generated from
services/backend/devtools/providers.py and must not drift from it.

No network, no Django. Run: python3 -m unittest test_providers_lockstep
"""

import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


class ProvidersLockstepTest(unittest.TestCase):
    def test_the_app_copy_matches_the_registry(self):
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'infra', 'scripts', 'gen_providers.py'), '--check'],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, f'{r.stderr}{r.stdout}')


if __name__ == '__main__':
    unittest.main()
