"""A docker cage joins the guarded bridge the installer made; nothing else changes network.

Structural: `docker network inspect` is stubbed. What the DOCKER-USER rules actually block is
proven on a box (`docs/SETUP_CAGE.md`).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage_net -v
"""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from setup_core import flag
from setup_engine import cage_net, container
from setup_engine.cage import CageMachine
from setup_engine.home_harness import isolate_home

DOCKER = container.Runtime(bin='docker', version='27', rootless=False)
PODMAN = container.Runtime(bin='podman', version='5', rootless=True)


def _inspect(code):
    return mock.patch.object(
        cage_net, 'subprocess', run=mock.Mock(return_value=subprocess.CompletedProcess([], code))
    )


class CageNetworkTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        env = mock.patch.dict('os.environ', {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(flag.NETWORK_ENV, None)
        # The mark the guard writes once its rules are in: present unless a test removes it.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mark = os.path.join(tmp.name, 'varic-cage-egress.ok')
        open(self.mark, 'w').close()
        patch = mock.patch.object(cage_net, 'MARK', self.mark)
        patch.start()
        self.addCleanup(patch.stop)

    def _machine(self, rt):
        return CageMachine('/tmp/ws', image='node:22', name='varic-x', runtime=rt)

    def _argv(self, rt):
        return self._machine(rt).create_argv()

    def test_a_docker_box_with_the_guarded_bridge_puts_every_cage_on_it(self):
        with _inspect(0):
            argv = self._argv(DOCKER)
        at = argv.index('--network')
        self.assertEqual(argv[at + 1], cage_net.NAME)
        # Ordinary DNS and no proxy: the rules drop private ranges, the internet stays open.
        self.assertNotIn('--dns=none', argv)
        self.assertFalse([t for t in argv if t.startswith('HTTP_PROXY=')])

    def test_without_the_bridge_the_default_network_is_used(self):
        with _inspect(1):
            self.assertNotIn('--network', self._argv(DOCKER))

    def test_podman_is_never_pointed_at_it(self):
        with _inspect(0) as sp:
            self.assertNotIn('--network', self._argv(PODMAN))
        sp.run.assert_not_called()

    def test_the_classifier_is_told_the_cage_is_guarded(self):
        with _inspect(0):
            self.assertTrue(self._machine(DOCKER).guarded)

    def test_a_bridge_whose_guard_never_came_up_is_not_used_and_not_guarded(self):
        os.remove(self.mark)
        with _inspect(0):
            machine = self._machine(DOCKER)
            argv = machine.create_argv()
        self.assertNotIn('--network', argv)
        self.assertFalse(machine.guarded)

    def test_podman_is_not_guarded(self):
        with _inspect(0):
            self.assertFalse(self._machine(PODMAN).guarded)

    def test_without_the_guard_a_network_client_in_the_cage_is_asked(self):
        from setup_engine.shell import SetupShell

        os.remove(self.mark)
        asked = []
        with _inspect(0), tempfile.TemporaryDirectory() as root:
            machine = self._machine(DOCKER)
            machine.root = root
            machine.resolve = lambda rel: root
            machine.display = lambda p: '.'
            shell = SetupShell(machine=machine, consent=lambda a, v, r: asked.append(a) or False)
            text, err = shell.call('run', {'argv': ['curl', 'https://example.com/']})
        self.assertTrue(err)
        self.assertEqual(asked, [['curl', 'https://example.com/']])
        self.assertIn('no egress guard', text)

    def test_the_deployments_own_network_still_wins(self):
        with mock.patch.dict('os.environ', {flag.NETWORK_ENV: 'varic-cage-egress'}), _inspect(0):
            argv = self._argv(DOCKER)
        self.assertEqual(argv[argv.index('--network') + 1], 'varic-cage-egress')


if __name__ == '__main__':
    unittest.main()
