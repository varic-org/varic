"""A private registry's login card (R439): secret-class, so it asks in Auto too; once per tool
per run; recommended only on proof; a yes hands the machine that tool's login for the rest of
the run, a no tells the agent to stop and report it; a box never asks. Verdict-only: the shell
drives a `RecordingMachine`, which executes nothing, under a temp HOME whose login files are
fakes.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_registry_login -v
"""

from __future__ import annotations

import os
import tempfile
import unittest

from setup_core import registry
from setup_engine.budget import Budget
from setup_engine.home_harness import RecordingMachine, isolate_home
from setup_engine.inbox import Inbox
from setup_engine.shell import SetupShell
from setup_engine.turns import set_autonomy

NPM_401 = (
    'npm error code E401\nnpm error 401 Unauthorized - GET '
    'https://npm.pkg.github.com/@acme%2fui - authentication token not provided\n'
)
NPM_404 = 'npm error 404 Not Found - GET https://registry.npmjs.org/@acme%2fui - Not found\n'


class _Failing(RecordingMachine):
    output = NPM_401

    def run(self, argv, *, cwd, timeout_s, **kw):
        super().run(argv, cwd=cwd, timeout_s=timeout_s, **kw)
        return {'exit_code': 1, 'output': self.output, 'duration_s': 0.0}


class RegistryLoginTest(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.root = tempfile.mkdtemp(dir=self.home)
        self.events: list = []
        self.reply = None
        self.inbox = Inbox(self._emit, hold_s=0)
        self.inbox.auto = True

    def _emit(self, ev):
        self.events.append(ev)
        if ev['event'] == 'needs_you' and self.reply is not None:
            self.inbox.answer(ev['ask']['id'], self.reply)

    def fake(self, rel):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as fh:
            fh.write('//npm.pkg.github.com/:_authToken=fake-token-for-tests\n')

    def shell(self, machine_cls=_Failing, **attrs):
        machine = machine_cls(self.root)
        machine.sandboxed = True
        for k, v in attrs.items():
            setattr(machine, k, v)
        sh = SetupShell(self.root, machine=machine, consent=self.inbox.consent, inbox=self.inbox)
        sh.budget = Budget(sandboxed=machine.sandboxed and not machine.disposable)
        self.addCleanup(sh.close)
        return sh

    def cards(self):
        return [e['ask'] for e in self.events if e['event'] == 'needs_you']

    def test_an_auth_failure_asks_even_in_auto_and_a_yes_hands_over_the_login(self):
        self.fake('.npmrc')
        self.reply = 'yes'
        sh = self.shell()
        text, err = sh.call('run', {'argv': ['npm', 'ci']})
        self.assertTrue(err)
        [card] = self.cards()
        self.assertEqual(card['key'], 'registry-login:npm')
        self.assertEqual(card['recommended'], 'yes')
        self.assertEqual(
            card['question'],
            'This project needs your private package login (`~/.npmrc`). '
            'Let setup use it for this run?',
        )
        self.assertEqual(card['options'], ['Allow', 'Don’t'])
        self.assertIn('run the install again', text)
        self.assertEqual(sh.machine.logins, frozenset({'npm'}))
        # Once per run: the next failure does not ask again, it says the login was refused.
        text, _ = sh.call('run', {'argv': ['npm', 'ci']})
        self.assertEqual(len(self.cards()), 1)
        self.assertIn('registry refused it', text)

    def test_a_missing_package_asks_without_recommending(self):
        self.fake('.npmrc')
        _Weak = type('_Weak', (_Failing,), {'output': NPM_404})
        self.shell(_Weak).call('run', {'argv': ['npm', 'ci']})
        self.assertEqual(self.cards()[0]['recommended'], '')

    def test_a_no_stops_the_retries_and_names_blocked_by(self):
        self.fake('.npmrc')
        self.reply = 'no'
        sh = self.shell()
        text, _ = sh.call('run', {'argv': ['npm', 'ci']})
        self.assertIn('needs your private registry login', text)
        self.assertIn('blocked_by', text)
        self.assertEqual(sh.machine.logins, frozenset())
        text, _ = sh.call('run', {'argv': ['npm', 'ci']})
        self.assertEqual(len(self.cards()), 1)
        self.assertIn('Stop retrying', text)

    def test_no_login_on_this_mac_is_no_card(self):
        text, _ = self.shell().call('run', {'argv': ['npm', 'ci']})
        self.assertEqual(self.cards(), [])
        self.assertIn('no npm registry login on this Mac', text)

    def test_the_projects_own_config_asks_before_the_first_install(self):
        self.fake('.npmrc')
        with open(os.path.join(self.root, '.npmrc'), 'w') as fh:
            fh.write('@acme:registry=https://npm.pkg.github.com\n')
        self.reply = 'yes'
        sh = self.shell(RecordingMachine)
        sh.call('run', {'argv': ['npm', 'ci']})
        [card] = self.cards()
        self.assertEqual((card['key'], card['recommended']), ('registry-login:npm', 'yes'))
        self.assertIn('npm.pkg.github.com', card['why'])
        self.assertEqual(sh.machine.ran[-1], ['npm', 'ci'])
        self.assertEqual(sh.machine.logins, frozenset({'npm'}))
        sh.call('run', {'argv': ['npm', 'run', 'build']})
        self.assertEqual(len(self.cards()), 1)

    def test_a_box_never_asks_and_is_told_it_is_blocked(self):
        self.fake('.npmrc')
        text, _ = self.shell(disposable=True).call('run', {'argv': ['npm', 'ci']})
        self.assertEqual(self.cards(), [])
        self.assertIn('needs your private registry login', text)

    def test_the_grant_never_outlives_the_run_and_auto_never_answers_it(self):
        again = Inbox(hold_s=0, approved=['registry-login:npm', 'docker compose up'])
        self.assertEqual(again.approved, {'containers'})
        self.fake('.npmrc')
        sh = self.shell()
        self.inbox.auto = False
        sh.call('run', {'argv': ['npm', 'ci']})
        conv = type('C', (), {'inbox': self.inbox, 'autonomy': 'manual'})()
        set_autonomy(conv, 'auto')
        self.assertEqual([a['key'] for a in self.inbox.pending()], ['registry-login:npm'])
        # A docker login is not a yes to starting containers.
        self.inbox.approved.add('registry-login:docker')
        self.assertEqual(self.inbox.names_granted('Can I start docker containers?'), '')
        self.assertEqual(registry.tool_of_key(self.inbox.pending()[0]['key']), 'npm')


if __name__ == '__main__':
    unittest.main()
