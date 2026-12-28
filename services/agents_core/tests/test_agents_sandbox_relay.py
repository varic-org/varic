import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agents_core import sandbox, sandbox_net


class Rt:
    bin, name = 'docker', 'docker'


class Docker:
    """A container runtime's networks and containers, as `sandbox._run` sees them."""

    def __init__(self, version='29.1.0', full=False):
        self.version, self.full = version, full
        self.nets, self.up, self.on, self.calls = {}, {}, {}, []

    def __call__(self, argv, **kw):
        self.calls.append(argv[1:])
        code, out = 0, ''
        match argv[1:]:
            case ['version', *_]:
                out = self.version
            case ['network', 'create', *_]:
                code, name = int(self.full), argv[-1]
                if not self.full:
                    label = argv[argv.index('--label') + 1] if '--label' in argv else ''
                    self.nets[name], self.on[name] = label, set()
            case ['network', 'connect', '--alias', _, net, box]:
                self.on[net].add(box)
            case ['network', 'disconnect', '-f', net, box]:
                self.on[net].discard(box)
            case ['network', 'rm', net]:
                code = int(net not in self.nets or bool(self.on[net]))
                if not code:
                    del self.nets[net], self.on[net]
            case ['network', 'ls', '--filter', want, *_]:
                out = '\n'.join(n for n, label in self.nets.items() if want == f'label={label}')
            case ['inspect', *_]:
                out = self.up.get(argv[-1], '')
            case ['rm', '-f', box]:
                self.up.pop(box, '')
                for boxes in self.on.values():
                    boxes.discard(box)
            case ['run', *_]:
                time.sleep(0.02)
                label = argv[argv.index('--label') + 1].split('=', 1)[1]
                self.up[argv[argv.index('--name') + 1]] = f'{label} true'
        return SimpleNamespace(returncode=code, stdout=out, stderr='all pools are used' * code)

    def started(self):
        return [c for c in self.calls if c[0] == 'run']


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.docker = Docker()
        for p in (
            patch.object(sandbox, '_run', side_effect=lambda *a, **kw: self.docker(*a, **kw)),
            patch.object(sandbox.proxy, 'port', return_value=5555),
            patch.object(sandbox.proxy, 'unix_socket'),
            patch.dict(sandbox_net.OPEN, clear=True),
        ):
            p.start()
            self.addCleanup(p.stop)

    def box(self, internet=True, rt=None):
        rt = rt or Rt()
        return sandbox.Box(
            rt, 'img', 't', None, '', sandbox.relay(rt, 'img', internet), internet
        )  # fmt: skip

    def test_runs_starting_together_share_one_relay_and_no_network(self):
        boxes, errors = [], []

        def turn():
            try:
                boxes.append(self.box())
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=turn) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((errors, len(self.docker.started())), ([], 1))
        self.assertEqual(len({b.network for b in boxes}), 4)
        relay = sandbox.relay_names(True)[1]
        self.assertEqual([self.docker.on[b.network] for b in boxes], [{relay}] * 4)

    def test_the_relay_answers_to_its_name_on_every_runs_network(self):
        for box in (self.box(), self.box()):
            self.assertIn(
                ['network', 'connect', '--alias', sandbox.RELAY_HOST, box.network,
                 sandbox.relay_names(True)[1]], self.docker.calls)  # fmt: skip

    def test_a_run_that_ends_takes_its_network_and_no_other(self):
        one, two = self.box(), self.box()
        one.close()
        self.assertEqual(list(self.docker.nets), [two.network])
        two.close()
        two.close()
        self.assertEqual(self.docker.nets, {})

    def test_a_network_this_process_did_not_open_is_never_removed(self):
        self.docker.nets['theirs'], self.docker.on['theirs'] = '', set()
        sandbox.Box(Rt(), 'img', 't', None, '', 'theirs', True).close()
        self.assertIn('theirs', self.docker.nets)

    def test_a_relay_started_again_is_back_on_the_runs_still_going(self):
        going = self.box()
        relay = sandbox.relay_names(True)[1]
        self.docker(['docker', 'rm', '-f', relay])
        self.box()
        self.assertEqual(self.docker.on[going.network], {relay})

    def test_a_new_process_removes_what_an_ended_one_left_and_the_shared_network(self):
        left, other = self.box().network, self.box(internet=False).network
        base = sandbox.relay_names(True)[0]
        self.docker.nets[base], self.docker.on[base] = '', set()
        sandbox_net.OPEN.clear()
        with patch.object(sandbox.proxy, 'port', return_value=6666), \
                patch.object(sandbox.os, 'getpid', return_value=1):  # fmt: skip
            new = self.box()
        self.assertEqual(set(self.docker.nets), {new.network, other})
        self.assertNotEqual(new.network, left)

    def test_two_agents_on_one_computer_never_touch_each_others_relay(self):
        for port, root in ((5555, '/d/box/1'), (6666, '/d/box/2'), (5555, '/d/box/1')):
            with patch.object(sandbox.proxy, 'port', return_value=port), \
                    patch.object(sandbox, 'RUN_DIR', sandbox.Path(root)):  # fmt: skip
                self.box()
        self.assertEqual((len(self.docker.up), len(self.docker.started())), (2, 2))
        self.assertEqual(len(self.docker.nets), 3)

    def test_no_room_for_another_network_says_so(self):
        self.docker.full = True
        with self.assertRaisesRegex(sandbox.Unavailable, 'all pools are used.*network prune'):
            self.box()
        self.assertEqual(sandbox_net.OPEN, {})

    def created(self, name):
        self.box(rt=SimpleNamespace(bin=name, name=name))
        return next(c for c in self.docker.calls if c[:2] == ['network', 'create'])

    def test_on_docker_the_computer_has_no_address_on_the_sandbox_network(self):
        argv = self.created('docker')
        self.assertIn('--internal', argv)
        self.assertEqual(argv[argv.index('-o') + 1], sandbox_net.ISOLATED)

    def test_podman_has_no_such_option(self):
        argv = self.created('podman')
        self.assertIn('--internal', argv)
        self.assertNotIn('-o', argv)

    def test_a_docker_that_cannot_isolate_the_network_is_refused(self):
        for version in ('27.5.1', '26.1.4', '20.10.24+dfsg1', '', '<no value>'):
            for on_box, says in ((True, 'on this worker'), (False, 'turn off Run in a sandbox')):
                self.docker = Docker(version)
                with self.subTest(version=version, on_box=on_box), \
                        patch.object(sandbox, 'ON_BOX', on_box), \
                        self.assertRaisesRegex(sandbox.Unavailable, f'Docker 28.*{says}'):  # fmt: skip
                    self.box()
                self.assertEqual(self.docker.nets, {})
