"""Setup in the repository's own image, as a conversation opens it on a box.

Asked once per project, never answered by Auto; every way it cannot happen -- no, no answer, a
failed build, an image missing a tool, a network docker cannot build through -- says so in one
sentence and the run carries on exactly as it would have. A repository with no Docker files
opens byte-for-byte as before.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_image_turn -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from setup_core.tests.test_compose_layout import BUILT
from setup_engine import agent as setup_agent
from setup_engine import cage_net, conversation, image_build, image_turn, runtime_turn
from setup_engine.container import Runtime
from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox
from setup_engine.runtime_install import StoreConfig
from setup_engine.runtime_prep import Prepared

DOCKERFILE = 'FROM python:3.11-slim\nWORKDIR /app\n'


class _Turn(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='varic-img-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.put('Dockerfile', DOCKERFILE)
        self.said, self.asked = [], []
        self.built = []
        self.carried = image_build.Carried('/app', deps=['node_modules'], glibc=True, fetch=True,
                                           provided={'python': 'Python 3.11.9'}, libc='2.36')  # fmt: skip
        for name, fake in (
            ('build', self._build),
            ('probe', lambda *a, **k: self.carried),
            ('prune', lambda *a, **k: None),
        ):
            p = mock.patch.object(image_build, name, side_effect=fake)
            p.start()
            self.addCleanup(p.stop)
        net = mock.patch.object(cage_net, 'network', return_value='')
        self.net = net.start()
        self.addCleanup(net.stop)
        self.build_why = ''

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write(text)

    def _build(self, rt_bin, root, src, tag, **kw):
        self.built.append((rt_bin, tag, kw.get('network', '')))
        return self.build_why

    def emit(self, ev):
        if ev.get('event') == 'said':
            self.said.append(ev['text'])
        if ev.get('event') == 'needs_you':
            self.asked.append(ev['ask'])

    def conv(self, allowed='', user='', rt='docker', auto=False, answer=None, idle_s=5.0):
        cancel = threading.Event()
        inbox = Inbox(self.emit, hold_s=0.2, where='the box', cancel=cancel)
        inbox.auto = auto
        conv = SimpleNamespace(
            image_ctx=image_turn.ImageCtx(7, Runtime(bin=rt), allowed=allowed, user=user),
            _machine_spec=lambda *a, **k: None, _ws=SimpleNamespace(path=self.root),
            inbox=inbox, cancel=cancel, idle_s=idle_s, _emit=self.emit, env={}, installing='',
            installing_at=0.0,
        )  # fmt: skip
        if answer is not None:

            def reply():
                while not inbox.pending():
                    time.sleep(0.02)
                inbox.answer(inbox.pending()[0]['id'], answer)

            threading.Thread(target=reply, daemon=True).start()
        return conv


class AskedOnceTest(_Turn):
    def test_a_yes_builds_and_chooses_the_image(self):
        got = image_turn.open_(self.conv(answer='yes'))
        (ask,) = self.asked
        self.assertEqual((ask['kind'], ask['key']), ('permission', 'repo-image:7'))
        self.assertIn('`Dockerfile`', ask['question'])
        self.assertRegex(got.image, r'^varic-repo/p7:[0-9a-f]{12}$')
        self.assertEqual(
            (got.root, got.user, got.store), ('/app', '0:0', 'varic-repo-p7-glibc2.36')
        )
        self.assertEqual(got.volumes, ('/app/node_modules',))
        self.assertEqual(got.provided, frozenset({'python'}))
        self.assertTrue(got.glibc)
        self.assertEqual(got.cage(), {'root': '/app', 'volumes': ('/app/node_modules',),
                                      'where': image_turn.WHERE})  # fmt: skip
        self.assertIn("this repository's own image", self.said[-1])

    def test_a_kept_yes_is_not_asked_again(self):
        got = image_turn.open_(self.conv(allowed='yes', user='1001:1001'))
        self.assertEqual(self.asked, [])
        self.assertEqual(got.user, '1001:1001')

    def test_auto_never_answers_it(self):
        conv = self.conv(auto=True, idle_s=0.5)
        seen = []
        threading.Timer(
            0.1, lambda: seen.append((conv.inbox.pending(), conv.inbox.covered()))
        ).start()
        self.assertIsNone(image_turn.open_(conv))
        ((pending, covered),) = seen
        self.assertEqual((len(pending), covered), (1, []))
        self.assertEqual(len(self.asked), 1)


class FallsBackTest(_Turn):
    def assert_usual(self, conv, *words):
        self.assertIsNone(image_turn.open_(conv))
        self.assertTrue(self.said, 'nothing was said')
        for w in words:
            self.assertIn(w, self.said[-1])

    def test_no(self):
        self.assert_usual(self.conv(answer='no'), 'without', 'not be asked again')
        self.assertEqual(self.built, [])

    def test_a_kept_no_builds_nothing_and_asks_nothing(self):
        self.assert_usual(self.conv(allowed='no'), 'without')
        self.assertEqual((self.asked, self.built), ([], []))

    def test_no_answer_by_idle_keeps_nothing_and_closes_the_card(self):
        conv = self.conv(idle_s=0.4)
        self.assert_usual(conv, 'Nobody answered', 'asks again')
        self.assertEqual((conv.inbox.pending(), self.built), ([], []))

    def test_a_failed_build(self):
        self.build_why = 'Building `Dockerfile` failed, so ... The build ended:\nERROR x'
        self.assert_usual(self.conv(allowed='yes'), 'ERROR x')

    def test_a_probe_that_finds_a_tool_missing(self):
        self.carried = 'The image has no sleep, which setup runs with, so ...'
        self.assert_usual(self.conv(allowed='yes'), 'no sleep')

    def test_a_walled_network_docker_cannot_build_through(self):
        self.net.return_value = 'varic-cage-egress'
        self.assert_usual(self.conv(allowed='yes'), 'walls')
        self.assertEqual((self.asked, self.built), ([], []))

    def test_podman_builds_through_the_walled_network(self):
        self.net.return_value = 'varic-cage-egress'
        self.assertIsNotNone(image_turn.open_(self.conv(allowed='yes', rt='podman')))
        self.assertEqual(self.built[0][2], 'varic-cage-egress')

    def test_a_foreign_platform_is_skipped_before_asking(self):
        self.put('Dockerfile', 'FROM --platform=linux/amd64 python:3.11\n')
        conv = self.conv()
        conv.here = {'arch': 'arm64'}
        self.assert_usual(conv, 'linux/amd64')
        self.assertEqual(self.asked, [])

    def test_a_database_the_image_cannot_host(self):
        self.put('.env', 'DATABASE_URL=postgres://u:p@localhost:5432/app\n')
        self.carried.glibc = False
        self.assert_usual(self.conv(allowed='yes'), 'postgres')


class ShapeTest(_Turn):
    def test_no_docker_files_nothing_happens(self):
        os.unlink(os.path.join(self.root, 'Dockerfile'))
        self.assertIsNone(image_turn.open_(self.conv()))
        self.assertEqual((self.said, self.asked, self.built), ([], [], []))

    def test_the_desktop_never_builds(self):
        conv = self.conv()
        conv._machine_spec = None
        self.assertIsNone(image_turn.open_(conv))
        conv.image_ctx, conv._machine_spec = None, lambda *a: None
        self.assertIsNone(image_turn.open_(conv))
        self.assertEqual(self.asked, [])

    def test_compose_volumes_and_only_deps_the_workspace_lacks(self):
        self.put('docker/Dockerfile.dev', DOCKERFILE)
        self.put('docker-compose.yml', BUILT)
        self.carried.root = '/srv/app'
        self.carried.deps = ['node_modules', '.venv']
        os.makedirs(os.path.join(self.root, '.venv'))
        got = image_turn.open_(self.conv(allowed='yes'))
        self.assertEqual(got.volumes, ('/srv/app/node_modules',))
        self.assertIn('`/srv/app`', image_turn.facts(SimpleNamespace(chosen=got)))


class Opened(Exception):
    pass


class ConversationTest(unittest.TestCase):
    """Through `Conversation._open`: the machine and the runtime pre-step get the choice."""

    def setUp(self):
        isolate_home(self)
        self.repo = tempfile.mkdtemp(prefix='varic-img-conv-')
        self.addCleanup(shutil.rmtree, self.repo, True)
        p = mock.patch.object(setup_agent, 'setup_model', return_value='model-x')
        p.start()
        self.addCleanup(p.stop)
        self.cfg = StoreConfig(root='/S', inner='/opt/varic/runtimes', mise_bin='/m', plane='cage',
                               image='node:22', user='')  # fmt: skip

    def open(self, chosen):
        got = {}

        def machine(path, **kw):
            got['kw'] = kw
            raise Opened

        conv = conversation.Conversation(
            self.repo, cancel=threading.Event(), machine=machine, runtimes=self.cfg,
            image=image_turn.ImageCtx(7, Runtime(bin='docker')),
        )  # fmt: skip
        with (
            mock.patch.object(image_turn, 'open_', return_value=chosen),
            mock.patch.object(runtime_turn.runtime_prep, 'prepare', side_effect=lambda *a, **k: got.setdefault('prep', k) and Prepared()),
            mock.patch.object(runtime_turn.os.path, 'isfile', return_value=True),
            mock.patch.object(runtime_turn.runtime_prep, 'native_or_cage', side_effect=lambda cfg, **k: got.setdefault('store', cfg)),
            self.assertRaises(Opened),
        ):  # fmt: skip
            conv.run()
        return got

    def test_no_image_opens_exactly_as_before(self):
        got = self.open(None)
        self.assertEqual(set(got['kw']), {'runtimes'})
        self.assertEqual(got['store'], self.cfg)
        self.assertEqual(got['prep']['provided'], frozenset())

    def test_a_chosen_image_reaches_the_machine_and_the_store(self):
        chosen = image_turn.Chosen('varic-repo/p7:abc', '/app', (), '0:0', frozenset({'python'}),
                                   glibc=True, store='varic-repo-p7')  # fmt: skip
        got = self.open(chosen)
        self.assertIs(got['kw']['chosen'], chosen)
        store = got['store']
        self.assertEqual(
            (store.image, store.user, store.store_key),
            ('varic-repo/p7:abc', '0:0', 'varic-repo-p7'),
        )
        self.assertEqual(got['prep']['provided'], frozenset({'python'}))

    def test_an_image_without_glibc_gets_no_store_installs(self):
        chosen = image_turn.Chosen('t', '/app', (), '0:0', frozenset(), glibc=False, store='s')
        got = self.open(chosen)
        self.assertNotIn('store', got)
        self.assertIsNone(got['prep'].get('installer', 'x'))
        self.assertIn('glibc', got['prep']['unavailable'])


if __name__ == '__main__':
    unittest.main()
