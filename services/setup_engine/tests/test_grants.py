"""One question, once (R439 §2): a yes covers the kind of action for the rest of the run, every
spelling of it, a retry included; a no stands for every spelling; a destructive step is never
covered; a prose question about a granted kind is not put up again.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_grants -v
"""

from __future__ import annotations

import threading
import unittest

from setup_engine.home_harness import isolate_home
from setup_engine.inbox import Inbox


class _Asks:
    def __init__(self, **kw):
        self.events: list = []
        self.inbox = Inbox(self.events.append, **kw)

    def asks(self):
        return [e['ask'] for e in self.events if e['event'] == 'needs_you']

    def answer_next(self, value):
        """Answer the first card put up, from another thread, while `consent` holds."""

        def go():
            while not self.asks():
                threading.Event().wait(0.01)
            self.inbox.answer(self.asks()[0]['id'], value)

        threading.Thread(target=go, daemon=True).start()


class GrantCoversTheKindTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_yes_to_docker_compose_covers_docker_compose_and_podman(self):
        a = _Asks(hold_s=5)
        a.answer_next('yes')
        self.assertTrue(a.inbox.consent(['docker', 'compose', 'up', '-d'], 'ask', 'why'))
        self.assertTrue(a.inbox.consent(['docker-compose', 'up'], 'ask', 'why'))
        self.assertTrue(a.inbox.consent(['podman', 'compose', 'up'], 'ask', 'why'))
        self.assertEqual(len(a.asks()), 1, a.asks())
        self.assertEqual(a.asks()[0]['key'], 'containers')

    def test_a_no_stands_for_every_spelling(self):
        a = _Asks(hold_s=5)
        a.answer_next('no')
        self.assertFalse(a.inbox.consent(['docker', 'compose', 'up'], 'ask', 'why'))
        self.assertFalse(a.inbox.consent(['docker-compose', 'up', '-d'], 'ask', 'why'))
        self.assertEqual(len(a.asks()), 1)

    def test_a_destructive_step_is_never_covered_by_a_grant(self):
        a = _Asks(hold_s=0, approved=['docker compose up'])
        self.assertTrue(a.inbox.consent(['docker', 'compose', 'build'], 'ask', 'why'))
        self.assertIsNone(a.inbox.consent(['docker', 'volume', 'rm', 'pgdata'], 'ask', 'why'))
        self.assertEqual([x['name'] for x in a.asks()], ['docker volume rm pgdata'])

    def test_another_spelling_while_the_card_is_open_waits_on_that_card(self):
        a = _Asks(hold_s=0)
        self.assertIsNone(a.inbox.consent(['docker', 'compose', 'up'], 'ask', 'why'))
        self.assertIsNone(a.inbox.consent(['docker-compose', 'up'], 'ask', 'why'))
        self.assertIsNone(a.inbox.consent(['docker', 'compose', 'up', '-d'], 'ask', 'why'))
        self.assertEqual(len(a.asks()), 1, a.asks())

    def test_a_new_run_starts_with_no_grants(self):
        a = _Asks(hold_s=5)
        a.answer_next('yes')
        self.assertTrue(a.inbox.consent(['docker', 'compose', 'up'], 'ask', 'why'))
        b = _Asks(hold_s=0)
        self.assertIsNone(b.inbox.consent(['docker', 'compose', 'up'], 'ask', 'why'))
        self.assertEqual(len(b.asks()), 1)


class NoProseReAskTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_asking_again_about_a_granted_kind_is_not_put_up(self):
        a = _Asks(hold_s=0, approved=['docker compose up -d'])
        text, is_error = a.inbox.ask_tool(
            {'question': 'Shall I go ahead and start the containers with docker-compose?'}
        )
        self.assertTrue(is_error)
        self.assertIn('already', text)
        self.assertEqual(a.asks(), [])

    def test_a_question_about_the_compose_file_volumes_or_another_container_is_asked(self):
        a = _Asks(hold_s=0, approved=['docker compose up -d'])
        for q in (
            'Should I use the dev profile in docker-compose.yml?',
            'Which compose file should I use, docker-compose.yml or compose.dev.yml?',
            'Do you want me to delete the docker volumes and start fresh?',
            'Can I stop the other postgres container that holds port 5432?',
            'Is the backend container meant to run migrations on start?',
        ):
            with self.subTest(q=q):
                self.assertEqual(a.inbox.names_granted(q), '')

    def test_an_unrelated_question_is_still_asked(self):
        a = _Asks(hold_s=0, approved=['docker compose up -d'])
        a.inbox.ask_tool({'question': 'Which port should the frontend use?'})
        self.assertEqual(len(a.asks()), 1)

    def test_would_you_like_me_to_start_the_containers_is_a_re_ask(self):
        a = _Asks(hold_s=0, approved=['docker compose up -d'])
        for q in (
            'Would you like me to start the Docker containers?',
            'Should we bring the containers up with docker compose?',
        ):
            with self.subTest(q=q):
                self.assertEqual(a.inbox.names_granted(q), 'containers')

    def test_names_granted_reads_the_kind(self):
        a = _Asks(approved=['nvm install 20'])
        self.assertEqual(
            a.inbox.names_granted('Can I install Node 20 with nvm?'), 'runtime:Node 20'
        )
        self.assertEqual(a.inbox.names_granted('Which database should I use?'), '')


if __name__ == '__main__':
    unittest.main()
