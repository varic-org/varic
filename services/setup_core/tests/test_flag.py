"""The one parser of `VARIC_SETUP_CAGE_ENABLED`, and the knobs beside it.

Default ON: a self-hoster runs their own repositories on their own box, so an absent variable
is consent. varic.ai turns it off by writing `0`. Both planes read THIS function -- the two
tests that prove that live beside each reader (`devtools/tests/test_setup_cloud.py`,
`orchestrator/tests/test_setup_cage.py`) and assert the same constant name.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_flag -v
"""

from __future__ import annotations

import unittest

from setup_core import flag


class EnabledTest(unittest.TestCase):
    def test_absent_means_on(self):
        self.assertTrue(flag.cage_enabled({}))

    def test_the_four_off_words_in_any_case_mean_off(self):
        for raw in ('0', 'false', 'FALSE', 'No', 'off', ' OFF '):
            self.assertFalse(flag.cage_enabled({flag.ENABLED_ENV: raw}), raw)

    def test_anything_else_means_on(self):
        for raw in ('1', 'true', 'yes', 'on', 'podman', ''):
            self.assertTrue(flag.cage_enabled({flag.ENABLED_ENV: raw}), repr(raw))

    def test_the_name_is_the_one_ops_files_write(self):
        self.assertEqual(flag.ENABLED_ENV, 'VARIC_SETUP_CAGE_ENABLED')


class KnobsTest(unittest.TestCase):
    def test_defaults_are_podman_on_its_own_runtime_and_network(self):
        self.assertEqual(flag.runtime({}), 'podman')
        self.assertEqual(flag.oci_runtime({}), '')
        self.assertEqual(flag.network({}), '')
        self.assertEqual(flag.proxy({}), '')

    def test_each_knob_reads_its_own_variable(self):
        env = {
            flag.RUNTIME_ENV: 'docker',
            flag.OCI_RUNTIME_ENV: 'runsc',
            flag.NETWORK_ENV: 'varic-cage-egress',
            flag.PROXY_ENV: 'http://10.89.0.10:8118',
        }
        self.assertEqual(flag.runtime(env), 'docker')
        self.assertEqual(flag.oci_runtime(env), 'runsc')
        self.assertEqual(flag.network(env), 'varic-cage-egress')
        self.assertEqual(flag.proxy(env), 'http://10.89.0.10:8118')


if __name__ == '__main__':
    unittest.main()
