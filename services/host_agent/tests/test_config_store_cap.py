"""The runtime store cap reads the way a person writes it, and a typo never crash-loops the
agent (a test box: `VARIC_RUNTIME_STORE_MAX_GB=20GB` -> ValueError at start, restart loop).

Run: PYTHONPATH=services python -m unittest host_agent.tests.test_config_store_cap -v
"""

from __future__ import annotations

import unittest

from host_agent import config

BASE = {'VARIC_URL': 'https://x', 'VARIC_HOST_TOKEN': 't'}


class StoreCapTest(unittest.TestCase):
    def cap(self, raw):
        return config.from_env({**BASE, config.RUNTIME_MAX_ENV: raw}).runtime_store_max_gb

    def test_a_number_with_or_without_its_unit(self):
        for raw, want in (('20', 20.0), ('20GB', 20.0), ('20 gb', 20.0), ('1.5', 1.5),
                          ('8G', 8.0), ('', 20.0)):  # fmt: skip
            self.assertEqual(self.cap(raw), want, raw)
        self.assertEqual(config.from_env(BASE).runtime_store_max_gb, 20.0)

    def test_anything_else_is_logged_and_the_default_used(self):
        for raw in ('lots', '-5', '0', '20TB', '1e3'):
            with self.assertLogs(config.log, 'WARNING'):
                self.assertEqual(self.cap(raw), config.DEFAULT_RUNTIME_MAX_GB, raw)


if __name__ == '__main__':
    unittest.main()
