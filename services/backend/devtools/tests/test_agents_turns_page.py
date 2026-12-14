import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import tag

from devtools.models import AgentTurn
from devtools.tests.test_cloud_agents import AgentCase


@tag('desktop')
class TurnsPageTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.ids = [
            AgentTurn.objects.create(
                agent_id=self.agent['id'], prompt=f'p{i}', session=1 + i % 2,
                status=AgentTurn.Status.DONE,
            ).pk
            for i in range(5)
        ]  # fmt: skip
        self.url = f'/api/agents/{self.agent["id"]}/turns/'

    def got(self, **params):
        r = self.client.get(self.url, params)
        self.assertEqual(r.status_code, 200)
        return [t['id'] for t in r.json()]

    def test_no_params_returns_every_turn_newest_first(self):
        self.assertEqual(self.got(), self.ids[::-1])

    def test_limit_returns_the_newest_page(self):
        self.assertEqual(self.got(limit=2), self.ids[:2:-1])

    def test_limit_is_clamped(self):
        self.assertEqual(self.got(limit=0), [self.ids[-1]])
        self.assertEqual(len(self.got(limit=10_000)), 5)

    def test_before_returns_older_turns_only(self):
        self.assertEqual(self.got(before=self.ids[2], limit=10), self.ids[1::-1])

    def test_one_extra_row_signals_more(self):
        first = self.got(limit=3)
        self.assertEqual(len(first), 3)
        rest = self.got(limit=3, before=first[-1])
        self.assertEqual(rest, self.ids[1::-1])
        self.assertEqual(self.got(limit=3, before=rest[-1]), [])

    def test_before_combines_with_session(self):
        self.assertEqual(self.got(session=1, before=self.ids[4]), [self.ids[2], self.ids[0]])
