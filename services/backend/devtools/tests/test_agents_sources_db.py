"""DB-GATED: an agent's DATABASES (R777) -- a database connected in Integrations is a source on
the agent's card, always Read only, briefed by name and queried through `query_database` at the
box's tool door. Only the DRIVER is faked (`_fakes.FakePostgres`): the rows, the card, the guard
and chat's own read-only tool are the real ones.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources_db"""

from unittest import mock

from agentbuilder.models import Connection
from devtools.tests.test_agents_sources import SourcesCase
from integrations.database import postgres
from integrations.database._fakes import Conn, Cursor, FakePostgres, resolving

CFG = {'engine': 'postgres', 'host': 'db.example', 'port': '5433', 'database': 'app', 'user': 'ro'}


class DatabaseCase(SourcesCase):
    def setUp(self):
        super().setUp()
        row = Connection(project=self.project, owner=self.user, integration='database',
                         name='app db', public_config=CFG)  # fmt: skip
        row.secret_config = {'password': 'hunter2'}
        row.save()
        self.db = row
        self.conn = Conn(Cursor())
        self.driver = FakePostgres(self.conn)
        for p in (mock.patch.object(postgres, '_driver', lambda: self.driver), resolving()):
            p.start()
            self.addCleanup(p.stop)

    def card(self):
        return self.client.get(f'/api/agents/sources/?project_id={self.project.id}').json()


class CardTests(DatabaseCase):
    def test_the_card_lists_a_database_as_a_read_only_source(self):
        got = {r['name']: r for r in self.card()}
        self.assertEqual((got['app db']['database'], got['app db']['host'], got['app db']['problem']),
                         (True, 'db.example', ''))  # fmt: skip
        self.assertFalse(got['Sentry']['database'])

    def test_a_turned_off_database_is_still_a_database_and_says_so(self):
        self.db.enabled = False
        self.db.save()
        got = {r['name']: r for r in self.card()}['app db']
        self.assertEqual((got['database'], got['problem']), (True, 'turned off in Integrations'))
        r = self.patch({'ids': [self.db.id], 'change': [self.db.id]})
        self.assertEqual(r.json()['sources'], {'ids': [str(self.db.id)], 'change': []})
        self.spec()
        self.assertIn(
            'app db — can’t be asked: turned off in Integrations', self.call('sources')['text']
        )

    def test_read_and_write_on_a_database_is_dropped(self):
        r = self.patch({'ids': [self.db.id], 'change': [self.db.id]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['sources'], {'ids': [str(self.db.id)], 'change': []})


class QueryTests(DatabaseCase):
    def test_the_brief_and_sources_name_the_database(self):
        spec = self.spec()
        self.assertIn('sources', spec['varic_tools'])
        brief = spec['agent']['instructions']
        self.assertIn('DATABASES you can query, by name: app db', brief)
        self.assertIn('query_database', brief)
        self.assertIn('app db (database, Read only', self.call('sources')['text'])

    def test_a_query_runs_read_only_and_dials_no_source(self):
        self.spec()
        got = self.call('query_database', connection='app db', sql='select id, name from users')
        self.assertIn('app db', got['text'])
        self.assertEqual((self.conn.commits, self.conn.rollbacks), (0, 1))
        self.assertEqual(self.dialled, [])

    def test_only_a_database_offers_the_group(self):
        self.patch({'ids': [self.db.id], 'change': []})
        spec = self.spec()
        self.assertIn('sources', spec['varic_tools'])
        self.assertNotIn('Sentry', spec['agent']['instructions'])

    def test_an_unticked_database_is_not_queried(self):
        self.patch({'ids': [self.sentry.id], 'change': []})
        spec = self.spec()
        self.assertNotIn('app db', spec['agent']['instructions'])
        got = self.call('query_database', connection='app db', sql='select 1')
        self.assertIn('no databases', got['error'])
        self.assertIsNone(self.driver.connect_kwargs)

    def test_the_same_query_with_the_same_answer_is_refused_after_the_fourth(self):
        self.spec()
        for _ in range(4):
            self.assertIn('text', self.call('query_database', connection='app db', sql='select 1'))
        got = self.call('query_database', connection='app db', sql='select 1')
        self.assertIn('refused for this turn', got['error'])
