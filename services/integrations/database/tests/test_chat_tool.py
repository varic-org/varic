"""`query_database` — the chat tool over the owned engine (GENERAL_CHAT_SPLIT_PLAN Phase 3,
D2a — R410 proposal): read-only, names the connection, never an exception.

Run from services/:
    python -m unittest integrations.database.tests.test_chat_tool -v

Plane-neutral, like `live.py` itself: rows arrive in the resolver's plain-dict shape
(`{'id', 'name', 'integration', 'public_config', 'enabled', 'secret_config'}`, the same
shape both planes' `_rows` produce) and the driver is `_fakes.FakePostgres`, so what is
pinned is the wiring — the read-only path with its rollback and no commit, the answer
naming the connection, an unknown name answered with a sentence listing the ones it has,
and the brief the model picks a connection from. A real server refusing a write is
`test_live_postgres.py`'s job.
"""

import importlib
import unittest
from unittest import mock

from integrations.database import postgres
from integrations.database._fakes import ROWS, Conn, Cursor, FakePostgres

CFG = {'engine': 'postgres', 'host': 'db.example', 'port': '5433', 'database': 'app', 'user': 'ro'}
SECRETS = {'password': 'hunter2'}


def _row(name='app db', rid=1, integration='database', **over):
    return {
        'id': rid,
        'name': name,
        'integration': integration,
        'public_config': CFG,
        'enabled': True,
        'secret_config': SECRETS,
        **over,
    }


def _tool():
    # Resolved per test, not at import: a module that does not exist yet fails each case by
    # name rather than turning the whole suite into one loader error.
    return importlib.import_module('integrations.database.chat_tool')


class QueryDatabaseTool(unittest.TestCase):
    def setUp(self):
        self.cursor = Cursor()
        self.conn = Conn(self.cursor)
        self.driver = FakePostgres(self.conn)
        patcher = mock.patch.object(postgres, '_driver', lambda: self.driver)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_query_runs_read_only_and_never_commits(self):
        _tool().query_database([_row()], 'app db', 'select count(*) from users')
        self.assertEqual(self.conn.commits, 0)
        self.assertEqual(self.conn.rollbacks, 1)
        self.assertTrue(self.conn.closed)

    def test_a_connection_naming_a_sqlite_file_reads_nothing_from_it(self):
        import os
        import sqlite3
        import tempfile

        path = os.path.join(tempfile.mkdtemp(), 'other.db')
        with sqlite3.connect(path) as db:
            db.execute('create table t (secret text)')
            db.execute("insert into t values ('their data')")
        db.close()
        row = _row(public_config={'engine': 'sqlite', 'path': path})
        answer = _tool().query_database([row], 'app db', 'select * from t')
        self.assertNotIn('their data', answer)

    def test_the_answer_names_the_connection_and_carries_the_rows(self):
        text = _tool().query_database([_row()], 'app db', 'select id, name from users')
        self.assertIsInstance(text, str)
        self.assertIn('app db', text)
        for row in ROWS:
            self.assertIn(row['name'], text)

    def test_an_unknown_connection_is_a_sentence_listing_the_ones_it_has(self):
        text = _tool().query_database([_row('app db'), _row('replica', rid=2)], 'nope', 'select 1')
        self.assertIsInstance(text, str)
        self.assertIn('nope', text)
        self.assertIn('app db', text)
        self.assertIn('replica', text)
        self.assertIsNone(self.driver.connect_kwargs, 'an unknown name must not dial anything')

    def test_a_connection_that_is_not_a_database_is_not_one_the_tool_knows(self):
        text = _tool().query_database([_row('sentry', integration='http')], 'sentry', 'select 1')
        self.assertIsInstance(text, str)
        self.assertIn('sentry', text)
        self.assertIsNone(self.driver.connect_kwargs)

    def test_a_turn_with_no_database_never_says_the_project_has_none(self):
        # The turn's rows are already narrowed by the Sources selection, so "none here" may
        # mean "unticked for this chat" — the refusal must be true of both.
        text = _tool().query_database([], 'app db', 'select 1')
        self.assertIn('app db', text)
        self.assertIn('Sources', text)
        self.assertNotIn('not a database of this project', text)
        self.assertNotIn('no database connections', text)
        self.assertIsNone(self.driver.connect_kwargs)

    def test_a_name_this_turn_lacks_is_not_called_a_stranger_to_the_project(self):
        text = _tool().query_database([_row('replica', rid=2)], 'app db', 'select 1')
        self.assertIn('Sources', text)
        self.assertIn('replica', text)
        self.assertNotIn('not a database of this project', text)

    def test_the_brief_names_every_database_connection_and_nothing_else(self):
        text = _tool().describe(
            [_row('app db'), _row('replica', rid=2), _row('sentry', rid=3, integration='http')]
        )
        self.assertIn('app db', text)
        self.assertIn('replica', text)
        self.assertNotIn('sentry', text)


if __name__ == '__main__':
    unittest.main()
