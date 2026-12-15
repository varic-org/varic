"""`query_database` on the cloud chat loop (GENERAL_CHAT_SPLIT_PLAN Phase 3, D2a — R410
proposal): offered by name, executed read-only over the project's database connections,
an unknown connection answered with a sentence.

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_query_database

The driver is `_fakes.FakePostgres` (test_live's twin), so what is pinned is the
dispatch — `_execute_tool` reaches the owned engine's read-only path for THIS project's
connection rows — and the rollback/no-commit that path guarantees.
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from agentbuilder.models import Connection
from integrations.database import postgres
from integrations.database._fakes import Conn, Cursor, FakePostgres, resolving

from .. import api
from ..factories import mkproject

CFG = {'engine': 'postgres', 'host': 'db.example', 'port': '5433', 'database': 'app', 'user': 'ro'}


class QueryDatabaseChatTool(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('qdb-u', 'q@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        row = Connection(
            project=self.project,
            owner=self.user,
            integration='database',
            name='app db',
            public_config=CFG,
        )
        row.secret_config = {'password': 'hunter2'}
        row.save()
        self.conn = Conn(Cursor())
        self.driver = FakePostgres(self.conn)
        for patcher in (mock.patch.object(postgres, '_driver', lambda: self.driver), resolving()):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_tool_is_offered_to_the_model(self):
        self.assertIn('query_database', [t['name'] for t in api.CHAT_TOOL_DEFINITIONS])

    def test_it_runs_read_only_and_names_the_connection(self):
        text = api._execute_tool(
            'query_database', {'connection': 'app db', 'sql': 'select 1'}, project=self.project
        )
        self.assertIn('app db', text)
        self.assertEqual(self.conn.commits, 0)
        self.assertEqual(self.conn.rollbacks, 1)

    def test_an_unknown_connection_is_a_sentence_not_an_exception(self):
        text = api._execute_tool(
            'query_database', {'connection': 'nope', 'sql': 'select 1'}, project=self.project
        )
        self.assertIsInstance(text, str)
        self.assertIn('nope', text)
        self.assertIn('app db', text)
        self.assertIsNone(self.driver.connect_kwargs)
