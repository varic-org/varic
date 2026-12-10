"""The pre-step inside a conversation: detection and install run before the machine exists
(so the cage starts with the store mounted), a named stop ends the run before any model call,
the laptop asks once through the inbox, and the outcome records the runtimes (plan §2).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_turn -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from host_agent.setup_unit import _ok_payload
from setup_core.frames import done_frame
from setup_core.runtimes import Resolved, RuntimeStop
from setup_engine import agent as setup_agent
from setup_engine import conversation, runtime_prep, runtime_turn
from setup_engine.home_harness import isolate_home
from setup_engine.runtime_install import StoreConfig
from setup_engine.tests.test_runtime_prep import FakeInstaller


class Opened(Exception):
    """Raised where the model session would open: everything before it has run."""


def _prepared(**kw):
    r = Resolved('node', '18.20.8', '18', 'frontend/.nvmrc', 'prebuilt',
                 bin_dirs=('/opt/varic/runtimes/mise/installs/node/18.20.8/bin',))  # fmt: skip
    base = dict(resolved=[r], path_prefix=list(r.bin_dirs), env={},
                mounts=[('/S/node_22', '/opt/varic/runtimes', 'ro')], facts='## Runtimes\n- Node',
                record={'node': '18.20.8'})  # fmt: skip
    return runtime_prep.Prepared(**{**base, **kw})


class _Conv(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.repo = tempfile.mkdtemp(prefix='varic-turn-')
        self.addCleanup(shutil.rmtree, self.repo, True)
        with open(os.path.join(self.repo, 'package.json'), 'w') as fh:
            fh.write('{}')
        self.order = []
        patch = mock.patch.object(setup_agent, 'setup_model', return_value='model-x')
        patch.start()
        self.addCleanup(patch.stop)

    def conv(self, **kw):
        kw.setdefault('runtimes', StoreConfig(root='/S', inner='/opt/varic/runtimes', mise_bin='/m',
                                              plane='cage', image='node:22'))  # fmt: skip
        return conversation.Conversation(self.repo, cancel=threading.Event(), **kw)

    def session(self, **_kw):
        self.order.append('session')
        raise Opened


class OrderTest(_Conv):
    def test_detection_and_install_come_before_the_cage_which_gets_them(self):
        got = {}

        def prepare(conv):
            self.order.append('prepare')
            return _prepared()

        def machine(path, runtimes=None):
            self.order.append('machine')
            got['runtimes'] = runtimes
            raise Opened

        conv = self.conv(machine=machine)
        with (
            mock.patch.object(runtime_turn, 'open_', side_effect=prepare),
            self.assertRaises(Opened),
        ):
            conv.run()
        self.assertEqual(self.order, ['prepare', 'machine'])
        self.assertEqual(got['runtimes'].mounts, [('/S/node_22', '/opt/varic/runtimes', 'ro')])

    def test_the_first_prompt_carries_the_facts_block(self):
        prompts = []
        conv = self.conv(machine=None, runtimes=None)
        conv.prepared = _prepared(facts='## Runtimes (installed by Varic)\n- Node 18.20.8')
        conv.shell = type('S', (), {'root': self.repo})()
        with mock.patch.object(
            conversation, 'task_prompt', side_effect=lambda *a, **k: prompts.append(k) or ''
        ):
            conv._first_prompt('')
        self.assertEqual(prompts[0]['runtimes'], conv.prepared.facts)

    def test_the_laptop_puts_the_store_first_on_its_machines_path(self):
        conv = self.conv(machine=None, runtimes=None)
        prepared = _prepared(path_prefix=['/S/native/mise/installs/node/18.20.8/bin'],
                             env={'VARIC_RUNTIME_STORE': '/S'}, mounts=[])  # fmt: skip
        with mock.patch.object(runtime_turn, 'open_', return_value=prepared):
            with mock.patch.object(conversation, 'open_session', side_effect=self.session):
                with self.assertRaises(Opened):
                    conv.run()
        env = conv.shell.machine.env
        self.assertTrue(
            env['PATH'].startswith('/S/native/mise/installs/node/18.20.8/bin' + os.pathsep)
        )
        self.assertEqual(env['VARIC_RUNTIME_STORE'], '/S')


class StopTest(_Conv):
    def test_a_named_stop_ends_the_run_before_the_machine_and_the_model(self):
        def machine(path, runtimes=None):
            self.fail('the machine was built after a stop')

        events = []
        conv = self.conv(machine=machine, on_event=events.append)
        sentence = 'This project asks for Python 2.7.18 (`.python-version`). Varic stops here.'
        with (
            mock.patch.object(runtime_turn, 'open_', side_effect=RuntimeStop(sentence)),
            mock.patch.object(conversation, 'open_session', side_effect=self.session),
        ):
            out = conv.run()
        self.assertEqual(self.order, [])
        self.assertEqual(out['blocked_by'], sentence)
        self.assertFalse(out['verified'])
        self.assertEqual(conv.state, conversation.DONE)
        self.assertIn('done', [e.get('event') for e in events])
        self.assertTrue(conv.torn.is_set())
        # No remedy in the sentence: the generic question.
        self.assertTrue(out['stop_report']['you_do'].startswith('How do you run this locally?'))

    def test_the_stops_own_remedy_is_what_you_do(self):
        sentence = ('Ruby 3.1.4 built without the `socket` extension on this Mac. Install Ruby '
                    '3.1.4 yourself (e.g. with Homebrew openssl) and put it on PATH.')  # fmt: skip
        conv = self.conv(machine=lambda *a, **k: self.fail('built'))
        with (
            mock.patch.object(runtime_turn, 'open_', side_effect=RuntimeStop(sentence, whole=True)),
            mock.patch.object(conversation, 'open_session', side_effect=self.session),
        ):
            out = conv.run()
        self.assertEqual(
            out['stop_report']['you_do'],
            'Install Ruby 3.1.4 yourself (e.g. with Homebrew openssl) and put it on PATH.',
        )

    def test_an_unanswered_question_pauses(self):
        conv = self.conv(machine=lambda p, runtimes=None: self.fail('built'))
        with mock.patch.object(runtime_turn, 'open_', return_value=None):
            conv.run()
        self.assertEqual(conv.state, conversation.PAUSED)


class ConsentThroughTheInboxTest(_Conv):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.repo, '.nvmrc'), 'w') as fh:
            fh.write('18\n')

    def open_with(self, inst, answer):
        conv = self.conv(
            machine=None,
            runtimes=StoreConfig(root='/S', inner='/S/native', mise_bin='/m', plane='native'),
        )
        conv._ws = type('W', (), {'path': self.repo})()
        asked = []

        def consent(argv, verdict, reason):
            asked.append(argv)
            return answer

        with (
            mock.patch.object(runtime_prep, 'native_or_cage', return_value=inst),
            mock.patch.object(runtime_turn.os.path, 'isfile', return_value=True),
            mock.patch.object(conv.inbox, 'consent', side_effect=consent),
        ):
            got = runtime_turn.open_(conv)
        return got, asked

    def test_asked_once_through_the_inbox(self):
        got, asked = self.open_with(FakeInstaller(available={'node': ['18.20.8']}), True)
        self.assertEqual(asked, [['varic-runtimes', 'install', 'node@18.20.8']])
        self.assertEqual(got.record, {'node': {'version': '18.20.8', 'source': 'store'}})

    def test_not_asked_when_already_in_the_store(self):
        got, asked = self.open_with(
            FakeInstaller(available={'node': ['18.20.8']}, store=('node@18.20.8',)), True
        )
        self.assertEqual(asked, [])
        self.assertEqual(got.resolved[0].how, 'store')

    def test_auto_allows_with_no_card(self):
        conv = self.conv(machine=None, autonomy='auto')
        events = []
        conv.inbox._emit = events.append
        self.assertTrue(
            conv.inbox.consent(['varic-runtimes', 'install', 'node@18.20.8'], 'ask', 'r')
        )
        self.assertEqual([e['event'] for e in events], ['auto_allowed'])

    def test_a_box_never_asks(self):
        conv = self.conv(machine=None)
        conv._ws = type('W', (), {'path': self.repo})()
        inst = FakeInstaller('cage', available={'node': ['18.20.8']})
        with (
            mock.patch.object(runtime_prep, 'native_or_cage', return_value=inst),
            mock.patch.object(runtime_turn.os.path, 'isfile', return_value=True),
            mock.patch.object(conv.inbox, 'consent', side_effect=AssertionError('asked')),
        ):
            got = runtime_turn.open_(conv)
        self.assertEqual(got.record, {'node': {'version': '18.20.8', 'source': 'store'}})


class RecordTest(unittest.TestCase):
    def test_the_outcome_carries_plan_runtimes_and_a_runbook_section(self):
        conv = type('C', (), {})()
        conv.prepared = _prepared()
        conv.outcome = {
            'verified': True,
            'runbook': '# Setup\n\nnpm ci\n',
            'end_check': [{'kind': 'http_ok'}],
        }
        runtime_turn.stamp(conv)
        runtime_turn.stamp(conv)  # once, however many turns settle
        out = conv.outcome
        self.assertEqual(out['runtimes'], {'node': '18.20.8'})
        self.assertEqual(out['runbook'].count('## Runtimes'), 1)
        self.assertIn('Node 18.20.8', out['runbook'])
        payload = _ok_payload(out, 'abc', None, 'this machine')
        self.assertEqual(payload['plan']['runtimes'], {'node': '18.20.8'})
        self.assertEqual(payload['frame']['runtimes'], payload['plan']['runtimes'])
        self.assertEqual(done_frame(out)['runtimes'], {'node': '18.20.8'})

    def test_no_runtimes_leaves_the_plan_as_it_was(self):
        out = {'verified': True, 'runbook': '# r', 'end_check': []}
        self.assertNotIn('runtimes', _ok_payload(out, '', None, 'here')['plan'])
        self.assertEqual(done_frame(out)['runtimes'], {})

    def test_a_blocked_run_has_no_runbook_to_stamp(self):
        conv = type('C', (), {})()
        conv.prepared = _prepared()
        conv.outcome = {'blocked_by': 'x', 'runbook': ''}
        runtime_turn.stamp(conv)
        self.assertEqual(conv.outcome['runbook'], '')


if __name__ == '__main__':
    unittest.main()
