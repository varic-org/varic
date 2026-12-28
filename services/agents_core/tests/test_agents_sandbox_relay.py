import subprocess
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import sandbox, sandbox_net


class Rt:
    bin, name = 'docker', 'docker'


class RelayTests(unittest.TestCase):
    def test_turns_starting_together_start_one_relay(self):
        state, errors, started = {'net': False, 'relay': ''}, [], []

        def run(argv, **kw):
            time.sleep(0.02)
            if argv[1:3] == ['network', 'inspect']:
                return SimpleNamespace(returncode=0 if state['net'] else 1)
            if argv[1:3] == ['network', 'create']:
                if state['net']:
                    raise subprocess.CalledProcessError(1, argv)
                state['net'] = True
            if argv[1] == 'version':
                return SimpleNamespace(stdout='29.1.0', returncode=0)
            if argv[1] == 'inspect':
                return SimpleNamespace(stdout=state['relay'], returncode=0)
            if argv[1] == 'rm':
                state['relay'] = ''
            if argv[1] == 'run':
                label = argv[argv.index('--label') + 1].split('=', 1)[1]
                state['relay'] = f'{label} true'
                started.append(label)
            return SimpleNamespace(returncode=0, stdout='')

        def turn():
            try:
                sandbox.relay(Rt(), 'img', True)
            except Exception as exc:
                errors.append(exc)

        with patch.object(sandbox, '_run', side_effect=run), \
                patch.object(sandbox.proxy, 'port', return_value=5555), \
                patch.object(sandbox.proxy, 'unix_socket'):  # fmt: skip
            threads = [threading.Thread(target=turn) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual((errors, len(started)), ([], 1))
        self.assertTrue(state['relay'].endswith(' true'))

    def test_two_agents_on_one_computer_never_touch_each_others_relay(self):
        up, removed = {}, []

        def run(argv, **kw):
            if argv[1] == 'inspect':
                return SimpleNamespace(stdout=up.get(argv[-1], ''), returncode=0)
            if argv[1] == 'rm':
                removed.extend([argv[-1]] if up.pop(argv[-1], '') else [])
            if argv[1] == 'run':
                label = argv[argv.index('--label') + 1].split('=', 1)[1]
                up[argv[argv.index('--name') + 1]] = f'{label} true'
            return SimpleNamespace(returncode=0, stdout='')

        networks = []
        with patch.object(sandbox, '_run', side_effect=run), \
                patch.object(sandbox.proxy, 'unix_socket'):  # fmt: skip
            for port, root in ((5555, '/d/box/1'), (6666, '/d/box/2'), (5555, '/d/box/1')):
                with patch.object(sandbox.proxy, 'port', return_value=port), \
                        patch.object(sandbox, 'RUN_DIR', sandbox.Path(root)):  # fmt: skip
                    networks.append(sandbox.relay(Rt(), 'img', True))
        self.assertEqual((removed, len(up), networks[0] == networks[2]), ([], 2, True))
        self.assertNotEqual(networks[0], networks[1])

    def network(self, name, version='', there=False):
        """The `network create` argv of a relay's start, or None when the network was there."""
        made = []

        def run(argv, **kw):
            if argv[1:3] == ['network', 'create']:
                made.append(argv)
            return SimpleNamespace(
                returncode=int(argv[1:3] == ['network', 'inspect'] and not there),
                stdout=version if argv[1] == 'version' else '',
            )

        rt = SimpleNamespace(bin=name, name=name)
        with patch.object(sandbox, '_run', side_effect=run), \
                patch.object(sandbox.proxy, 'port', return_value=5555), \
                patch.object(sandbox.proxy, 'unix_socket'):  # fmt: skip
            sandbox.relay(rt, 'img', True)
        return made[0] if made else None

    def test_on_docker_the_computer_has_no_address_on_the_sandbox_network(self):
        argv = self.network('docker', '28.0.4\n')
        self.assertIn('--internal', argv)
        self.assertEqual(argv[argv.index('-o') + 1], sandbox_net.ISOLATED)
        self.assertNotIn('-o', self.network('podman'))
        self.assertIsNone(self.network('docker', '28.0.4', there=True))

    def test_a_docker_that_cannot_isolate_the_network_is_refused(self):
        for version in ('27.5.1', '26.1.4', '20.10.24+dfsg1', '', '<no value>'):
            for on_box, says in ((True, 'on this worker'), (False, 'turn off Run in a sandbox')):
                with self.subTest(version=version, on_box=on_box), \
                        patch.object(sandbox, 'ON_BOX', on_box), \
                        self.assertRaisesRegex(sandbox.Unavailable, f'Docker 28.*{says}'):  # fmt: skip
                    self.network('docker', version)
