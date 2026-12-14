"""The box's start-up probe: what it reports, and that it runs its own script.

Run: PYTHONPATH=services python -m unittest host_agent.tests.test_probe -v
"""

import unittest
from unittest import mock

from host_agent import config, probe
from setup_engine import container

CFG = config.Config(url='https://uat.varic.ai', token='t' * 8, name='ci-box-1')
DOCKER = container.Runtime(bin='docker', version='28.4.0')


class TestTheProbeSaysWhetherCagesAreGuarded(unittest.TestCase):
    def _probe(self, network):
        out = 'START ROOT_READONLY TMP_WRITABLE HOME_WRITABLE WORKSPACE_WRITABLE max'
        with (
            mock.patch.object(probe, '_run', return_value=(0, out)),
            mock.patch.object(probe, '_tool_versions', return_value={}),
            mock.patch.object(probe.cage_net, 'network', return_value=network),
            mock.patch.object(probe, '_free_gb', return_value=50),
            mock.patch.object(probe, '_probe_dir', return_value=None),
        ):
            return probe.run(CFG, DOCKER)

    def test_a_box_without_the_egress_guard_reports_it(self):
        self.assertFalse(self._probe('')['egress_guard'])
        self.assertTrue(self._probe('varic-setup-cage')['egress_guard'])

    def test_two_probes_at_once_do_not_share_a_container_name(self):
        out = 'START ROOT_READONLY TMP_WRITABLE HOME_WRITABLE WORKSPACE_WRITABLE max'
        names = []

        def run(argv, timeout=None):
            names.append(argv[argv.index('--name') + 1])
            return 0, out

        with (
            mock.patch.object(probe, '_run', side_effect=run),
            mock.patch.object(probe, '_tool_versions', return_value={}),
            mock.patch.object(probe.cage_net, 'network', return_value=''),
            mock.patch.object(probe, '_free_gb', return_value=50),
            mock.patch.object(probe, '_probe_dir', return_value=None),
        ):
            probe.run(CFG, DOCKER)
            probe.run(CFG, DOCKER)
        self.assertEqual(len(set(names)), 2)


class TestTheProbeRunsItsScriptNotSleep(unittest.TestCase):
    def test_the_probe_script_is_the_entrypoint_not_an_argument_to_sleep(self):
        out = 'START ROOT_READONLY TMP_WRITABLE HOME_WRITABLE WORKSPACE_WRITABLE max'
        seen = []

        def run(argv, timeout=None):
            seen.append(argv)
            return 0, out

        with (
            mock.patch.object(probe, '_run', side_effect=run),
            mock.patch.object(probe, '_tool_versions', return_value={}),
            mock.patch.object(probe.cage_net, 'network', return_value=''),
            mock.patch.object(probe, '_free_gb', return_value=50),
            mock.patch.object(probe, '_probe_dir', return_value=None),
        ):
            self.assertTrue(probe.run(CFG, DOCKER)['ok'])
        argv = seen[0]
        self.assertEqual(argv.count('--entrypoint'), 1)
        self.assertEqual(argv[argv.index('--entrypoint') + 1], 'sh')
        self.assertEqual(argv[argv.index(probe.PROBE_IMAGE) + 1], '-c')
        self.assertNotIn('sleep', argv)


if __name__ == '__main__':
    unittest.main()
