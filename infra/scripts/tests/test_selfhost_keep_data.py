"""The installer picks up what `varic uninstall --keep-data` kept (/etc/varic/kept-data, R729):
the same install brings the server back on its own data, and refuses, saying how to recover,
when that data is gone or from a newer varic. Fixture: selfhost_release_base.py.

    python3 -m unittest discover -s infra/scripts/tests -p test_selfhost_keep_data.py
"""

import os
import unittest

import selfhost_release_base as base
from selfhost_release_base import SETUP_FAKES

SETUP = 'setup_release --domain varic.example.com --email ops@example.com --box 0'


class KeptData(base.Release):
    def setUp(self):
        super().setUp()
        self.marker = os.path.join(self.root, 'etc', 'varic', 'kept-data')

    def keep(self, version='0.3.0'):
        self.installed()
        with open(self.marker, 'w') as fh:
            fh.write(
                f'version={version}\ndomain=varic.example.com\ntrial=0\nat=20261207T101500Z\nbackup=\n'
            )

    def setup(self, **env):
        return self.run_in(self.new, SETUP_FAKES + SETUP, **env)

    def test_kept_data_is_picked_up_and_the_marker_goes_once_installed(self):
        self.keep()
        r = self.setup(OLD_VOLUME='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('picking up the data kept on 20261207T101500Z (varic 0.3.0)', r.stdout)
        self.assertIn('migrate', self.lines())
        self.assertTrue(os.path.exists(os.path.join(self.opt, '.installed')))
        self.assertFalse(os.path.exists(self.marker))

    def test_a_setup_that_fails_before_it_finishes_keeps_the_marker(self):
        self.keep()
        r = self.setup(OLD_VOLUME='1', RESTARTING='celery')
        self.assertEqual(r.returncode, 1)
        self.assertIn('celery celery is not up', r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.opt, '.installed')))
        self.assertTrue(os.path.exists(self.marker))

    def test_kept_data_whose_database_is_gone_stops_and_says_how_to_recover(self):
        self.keep()
        r = self.setup()
        self.assertEqual(r.returncode, 1)
        for part in (
            'varic_postgres_data',
            '/root/varic-final-',
            'Restore onto a fresh server',
            'sudo rm -r /etc/varic /var/lib/varic',
        ):
            self.assertIn(part, r.stderr)
        self.assertNotIn('migrate', self.lines())
        self.assertTrue(os.path.exists(self.marker))

    def test_kept_data_from_a_newer_varic_stops(self):
        self.keep('0.10.0')
        r = self.setup(OLD_VOLUME='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('this data is from varic 0.10.0', r.stderr)
        self.assertIn('https://get.varic.ai/v/0.10.0', r.stderr)
        self.assertNotIn('migrate', self.lines())

    def test_without_a_marker_an_env_and_a_volume_are_a_rerun_as_before(self):
        self.installed()
        r = self.setup(OLD_VOLUME='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('picking up', r.stdout)

    def test_a_volume_without_an_env_still_stops_a_first_install(self):
        r = self.setup(OLD_VOLUME='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('docker volume rm varic_postgres_data', r.stderr)


if __name__ == '__main__':
    unittest.main()
