"""Auto / Manual, switchable mid-run (R439 §1). Auto runs machine-level steps without asking and
says it did; destructive steps, the network a machine sits on, dependency changes and secrets
still ask. A flip takes effect at the next step: to Auto answers the cards it covers.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_autonomy -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from setup_core import classify_rules
from setup_engine.conversation import Conversation
from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox


class _Asks:
    def __init__(self, **kw):
        self.events: list = []
        self.inbox = Inbox(self.events.append, **kw)

    def named(self, name):
        return [e for e in self.events if e['event'] == name]


class AutoConsentTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_auto_starts_containers_without_a_card_and_says_so(self):
        a = _Asks(hold_s=0)
        a.inbox.auto = True
        self.assertTrue(a.inbox.consent(['docker', 'compose', 'up', '-d'], 'ask', 'why'))
        self.assertEqual(a.named('needs_you'), [])
        self.assertEqual(
            a.named('auto_allowed'),
            [{'event': 'auto_allowed', 'name': 'docker compose up -d', 'key': 'containers'}],
        )

    def test_auto_does_not_ask_to_look_at_docker_or_to_make_a_network(self):
        a = _Asks(hold_s=0)
        a.inbox.auto = True
        for argv in (
            ['docker', 'network', 'ls'],
            ['docker', 'network', 'inspect', 'zz-shared'],
            ['docker', 'network', 'create', 'zz-shared'],
            ['docker', 'ps', '-a'],
            ['docker', 'images'],
            ['docker', 'inspect', 'zz-web-1'],
            ['docker', 'compose', 'ps'],
            ['docker', 'compose', 'config'],
            ['docker', 'compose', 'logs', 'web'],
            # The long spellings of the same looks.
            ['docker', 'container', 'ls', '-a', '-f', 'name=zz-search'],
            ['docker', 'container', 'inspect', 'zz-web-1'],
            ['docker', 'container', 'logs', 'zz-web-1'],
            ['docker', 'image', 'ls'],
            ['docker', 'volume', 'ls'],
        ):
            with self.subTest(argv=argv):
                self.assertTrue(a.inbox.consent(argv, 'ask', 'why'))
        self.assertEqual(a.named('needs_you'), [])

    def test_auto_still_asks_before_a_network_or_a_container_goes(self):
        a = _Asks(hold_s=0)
        a.inbox.auto = True
        asked = (
            ['docker', 'network', 'rm', 'zz-shared'],
            ['docker', 'network', 'prune', '-f'],
            ['docker', 'network', 'disconnect', 'zz-shared', 'zz-web-1'],
            ['docker', 'stop', 'zz-web-1'],
            ['docker', 'rm', '-f', 'zz-web-1'],
            ['docker', 'exec', 'zz-web-1', 'rm', '-rf', 'data'],
            ['docker', 'pause', 'zz-web-1'],
            ['docker', 'container', 'stop', 'zz-web-1'],
            ['docker', 'container', 'rm', 'zz-web-1'],
            ['docker', 'container', 'prune', '-f'],
            ['docker', 'image', 'rm', 'zz-image'],
            ['docker', 'volume', 'rm', 'zz-data'],
            ['docker', 'volume', 'prune', '-f'],
            ['docker', 'network', 'create', '-d', 'macvlan', '-o', 'parent=en0', 'zz-net'],
            ['./docker', 'compose', 'up', '-d'],
            ['./docker', 'network', 'create', 'zz-net'],
            ['env', 'DOCKER_HOST=tcp://zz.example:2375', 'docker', 'compose', 'up', '-d'],
            ['bash', '-lc', 'docker network create zz; docker volume rm zz-victim'],
            ['timeout', '60', 'env', 'COMPOSE_PROJECT_NAME=zz-other', 'docker', 'compose', 'up'],
            ['docker', 'compose', '-p', 'zz-other', 'up', '-d'],
            ['perl', "-eunlink 'zz-victim'"],
        )
        for argv in asked:
            with self.subTest(argv=argv):
                self.assertIsNone(a.inbox.consent(argv, 'ask', 'why'))
        self.assertEqual(len(a.named('needs_you')), len(asked))
        self.assertEqual(a.named('auto_allowed'), [])

    def _stop_card(self, argv, trusted):
        a = _Asks(hold_s=0)
        a.inbox.auto = True
        a.inbox.env = {'COMPOSE_PROJECT_NAME': 'varic-shop-7'}
        seen = []
        row = json.dumps(
            {
                'ID': '05a05db0d39d' + '0' * 52,
                'Names': 'other-shop-db-1',
                'Labels': 'com.docker.compose.project=other-shop',
            }
        )
        a.inbox.probe = lambda lists: seen.append(lists) or row
        with mock.patch.object(classify_rules, 'TRUSTED_DIRS', (trusted,)):
            self.assertIsNone(a.inbox.consent(argv, 'ask', 'why'))
        return a.named('needs_you')[0]['ask'], seen

    def test_a_stop_card_says_whose_containers_they_are(self):
        trusted = tempfile.mkdtemp(prefix='zz-trusted-')
        self.addCleanup(shutil.rmtree, trusted, True)
        docker = os.path.join(trusted, 'docker')
        with open(docker, 'w') as fh:
            fh.write('#!/bin/sh\n')
        os.chmod(docker, 0o755)
        ask, seen = self._stop_card(['docker', 'stop', '05a05db0d39d'], trusted)
        self.assertIn('`other-shop-db-1` is not this project’s', ask['question'])
        self.assertEqual(ask['recommended'], 'no')
        self.assertEqual([lists[0] for lists in seen], [os.path.realpath(docker)])
        # A file of the agent's with docker's name: nothing of it runs before the answer.
        ask, seen = self._stop_card(['./docker', 'stop', '05a05db0d39d'], trusted)
        self.assertEqual(seen, [])
        self.assertIn('Varic could not identify it', ask['question'])
        self.assertEqual(ask['recommended'], 'no')

    def test_auto_still_asks_what_destroys_or_reaches_the_network(self):
        a = _Asks(hold_s=0)
        a.inbox.auto = True
        for argv in (
            ['docker', 'volume', 'rm', 'pgdata'],
            ['docker', 'system', 'prune', '-af'],
            ['curl', 'http://169.254.169.254/latest/'],
            ['npm', 'install', 'lodash'],
        ):
            with self.subTest(argv=argv):
                self.assertIsNone(a.inbox.consent(argv, 'ask', 'why'))
        self.assertEqual(len(a.named('needs_you')), 4)
        self.assertEqual(a.named('auto_allowed'), [])

    def test_auto_still_asks_for_a_secret(self):
        a = _Asks(hold_s=0)
        a.inbox.auto = True
        a.inbox.ask_tool({'question': 'Stripe key?', 'kind': 'secret', 'name': 'STRIPE_KEY'})
        self.assertEqual(a.named('needs_you')[0]['ask']['kind'], 'secret')


class FlipTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def _conv(self):
        events: list = []
        conv = Conversation('/nonexistent', model='m', on_event=events.append, hold_s=0)
        return conv, events

    def test_flip_to_auto_answers_the_open_cards_it_covers_and_leaves_the_rest(self):
        conv, events = self._conv()
        conv.inbox.consent(['docker', 'compose', 'up'], 'ask', 'why')
        conv.inbox.consent(['docker', 'volume', 'rm', 'pgdata'], 'ask', 'why')
        conv.set_autonomy('auto')
        open_ = conv.inbox.pending()
        self.assertEqual([a['name'] for a in open_], ['docker volume rm pgdata'])
        self.assertIn('containers', conv.inbox.approved)
        answered = [e for e in events if e['event'] == 'answered']
        self.assertEqual([e['value'] for e in answered], ['yes (Auto)'])
        self.assertTrue(conv.inbox.has_mail())
        self.assertIn('Auto', conv.inbox.take())

    def test_flip_back_to_manual_asks_at_the_next_step(self):
        conv, events = self._conv()
        conv.set_autonomy('auto')
        conv.set_autonomy('manual')
        self.assertIsNone(conv.inbox.consent(['docker', 'compose', 'up'], 'ask', 'why'))
        self.assertEqual(len([e for e in events if e['event'] == 'needs_you']), 1)

    def test_an_unknown_value_is_manual(self):
        conv = Conversation('/nonexistent', model='m', autonomy='yolo')
        self.assertEqual(conv.autonomy, 'manual')
        self.assertFalse(conv.inbox.auto)
        self.assertTrue(Conversation('/nonexistent', model='m', autonomy='auto').inbox.auto)


if __name__ == '__main__':
    unittest.main()
