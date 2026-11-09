"""`LiveDatabaseBackend` against a FAKE driver: what it asks the driver to do.

Run from services/:
    python -m unittest integrations.database.tests.test_live -v

Plumbing only — the connect arguments, the read-only session flag, the row cap, the
refusals that must fire BEFORE the driver is touched, and the sentence a machine with no
driver gets. The feature itself (a real Postgres honouring the read-only session, a real
COMMIT, a real refused password) is `test_live_postgres.py`, which boots a cluster; a fake
proves the wiring and nothing more (BUILDING_SMART_FEATURES R1's driver twin).
"""

import sys
import unittest
from unittest import mock

from integrations.database import errors, live, postgres
from integrations.database._fakes import ROWS, Conn, Cursor, FakePostgres

CFG = {'engine': 'postgres', 'host': 'db.example', 'port': '5433', 'database': 'app', 'user': 'ro'}
SECRETS = {'password': 'hunter2'}


class _PgError(Exception):
    """Shaped like a psycopg2 error: a SQLSTATE in `pgcode` (None for a connection-phase
    failure, which is how the driver really reports one)."""

    def __init__(self, message, pgcode=None):
        super().__init__(message)
        self.pgcode = pgcode


class OperationalError(_PgError):
    pass


class ProgrammingError(_PgError):
    pass


class InterfaceError(_PgError):
    pass


class LiveBackendWiring(unittest.TestCase):
    def _backend(self, cfg=CFG, secrets=SECRETS, cursor=None):
        cursor = cursor or Cursor()
        conn = Conn(cursor)
        driver = FakePostgres(conn)
        patcher = mock.patch.object(postgres, '_driver', lambda: driver)
        patcher.start()
        self.addCleanup(patcher.stop)
        return live.LiveDatabaseBackend(cfg, secrets), driver, conn, cursor

    def test_a_port_that_is_not_a_number_refuses_by_sentence_before_dialling(self):
        # The port field is free text on the form; `int('5432a')` used to surface as
        # "database error: ValueError". Same helper as MySQL's (`base.port_of`).
        backend, driver, _conn, _cur = self._backend(cfg={**CFG, 'port': '5432a'})
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        self.assertEqual(str(raised.exception), live.BAD_PORT)
        self.assertIsNone(driver.connect_kwargs)

    def test_connects_with_the_rows_config_its_secret_and_a_statement_timeout(self):
        backend, driver, _conn, _cur = self._backend()
        backend.run_sql('select 1')
        self.assertEqual(
            driver.connect_kwargs,
            {
                'host': 'db.example',
                'port': 5433,
                'dbname': 'app',
                'user': 'ro',
                'password': 'hunter2',
                'connect_timeout': 8,
                'options': '-c statement_timeout=60000',
            },
        )

    def test_the_timeout_is_per_call_and_a_write_defaults_longer(self):
        backend, driver, _conn, _cur = self._backend()
        backend.fetch('select 1', timeout_s=5)
        self.assertEqual(driver.connect_kwargs['options'], '-c statement_timeout=5000')
        backend.run_write('update t set x = 1')
        self.assertEqual(driver.connect_kwargs['options'], '-c statement_timeout=300000')

    def test_a_read_only_query_runs_as_a_server_side_cursor_in_a_rolled_back_transaction(self):
        # NOT autocommit and NOT a client-side cursor: `set_session(readonly=True)` alone is a
        # default a multi-statement string flips (`SET TRANSACTION READ WRITE; …`). A named
        # cursor is DECLARE … CURSOR FOR <sql> — one statement, inside a transaction the
        # session opened read-only — and the rollback means nothing it did survives.
        backend, _driver, conn, _cur = self._backend()
        backend.run_sql('select 1', read_only=True)
        self.assertEqual(conn.session, {'readonly': True, 'autocommit': False})
        self.assertTrue(conn.cursor_name, 'a read-only query must run through a NAMED cursor')
        self.assertEqual((conn.rollbacks, conn.commits), (1, 0))

    def test_an_opted_out_query_runs_in_a_normal_session_on_a_plain_cursor(self):
        backend, _driver, conn, _cur = self._backend()
        backend.run_sql('select 1', read_only=False)
        self.assertIsNone(conn.session)
        self.assertIsNone(conn.cursor_name)

    def test_fetch_reports_the_path_it_ran_not_the_request(self):
        backend, _driver, _conn, _cur = self._backend()
        self.assertEqual(
            backend.fetch('select 1', read_only=True), {'rows': ROWS, 'read_only': True}
        )
        self.assertEqual(
            backend.fetch('select 1', read_only=False), {'rows': ROWS, 'read_only': False}
        )

    def test_rows_come_back_as_dicts_capped_at_500_and_the_connection_is_closed(self):
        backend, driver, conn, cur = self._backend()
        rows = backend.run_sql('select id, name from t')
        self.assertEqual(rows, ROWS)
        self.assertEqual(cur.fetched, [500])
        self.assertEqual(cur.executed, ['select id, name from t'])
        self.assertIs(conn.factory, driver.extras.RealDictCursor)
        self.assertTrue(conn.closed)

    def test_driver_types_come_back_as_json_values(self):
        import datetime
        import decimal
        import json

        row = {
            'a': decimal.Decimal('5.00'),
            'b': decimal.Decimal('1.25'),
            'c': datetime.date(2026, 1, 2),
            'd': None,
        }
        backend, _d, _c, _cur = self._backend(cursor=Cursor(rows=[row]))
        rows = backend.run_sql('select 1')
        self.assertEqual(rows, [{'a': 5, 'b': 1.25, 'c': '2026-01-02', 'd': None}])
        json.dumps(rows)

    def test_a_statement_with_no_result_set_returns_no_rows(self):
        backend, _driver, _conn, cur = self._backend(cursor=Cursor(description=False))
        self.assertEqual(backend.run_sql('set search_path to x', read_only=False), [])
        self.assertEqual(cur.fetched, [])

    def test_a_blank_host_refuses_before_touching_the_driver(self):
        for host in ('', '   ', None):
            with self.subTest(host=host):
                backend, driver, _conn, _cur = self._backend(cfg={**CFG, 'host': host})
                with self.assertRaises(errors.DatabaseError) as raised:
                    backend.run_sql('select 1')
                self.assertEqual(str(raised.exception), live.NO_HOST)
                self.assertIsNone(driver.connect_kwargs)

    def test_an_engine_no_file_serves_refuses_before_touching_the_driver(self):
        backend, driver, _conn, _cur = self._backend(cfg={**CFG, 'engine': 'oracle'})
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        self.assertIn("'oracle'", str(raised.exception))
        self.assertIn('(MySQL / Postgres only)', str(raised.exception))
        self.assertIsNone(driver.connect_kwargs)

    def test_a_missing_engine_means_postgres(self):
        cfg = dict(CFG)
        del cfg['engine']
        backend, driver, _conn, _cur = self._backend(cfg=cfg)
        backend.run_sql('select 1')
        self.assertIsNotNone(driver.connect_kwargs)

    def test_an_empty_query_refuses_before_touching_the_driver(self):
        for query in ('', '   ', None):
            with self.subTest(query=query):
                backend, driver, _conn, _cur = self._backend()
                with self.assertRaises(errors.DatabaseError) as raised:
                    backend.run_sql(query)
                self.assertEqual(str(raised.exception), live.EMPTY_QUERY)
                self.assertIsNone(driver.connect_kwargs)

    def test_a_missing_driver_refuses_with_a_sentence(self):
        # The REAL `_driver`: block the import the way an unbundled runtime would.
        backend = live.LiveDatabaseBackend(CFG, SECRETS)
        with mock.patch.dict(sys.modules, {'psycopg2': None, 'psycopg2.extras': None}):
            with self.assertRaises(errors.DatabaseError) as raised:
                backend.run_sql('select 1')
        self.assertEqual(str(raised.exception), postgres.DRIVER_MISSING)

    def test_run_write_commits_and_reports_the_rowcount(self):
        backend, _driver, conn, cur = self._backend(cursor=Cursor(rowcount=3))
        self.assertEqual(backend.run_write('update t set x = 1'), {'rowcount': 3})
        self.assertEqual(conn.commits, 1)
        self.assertIsNone(conn.session)  # never read-only
        self.assertTrue(conn.closed)
        self.assertEqual(cur.executed, ['update t set x = 1'])

    def test_an_empty_statement_refuses_before_touching_the_driver(self):
        backend, driver, _conn, _cur = self._backend()
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_write('  ')
        self.assertEqual(str(raised.exception), live.EMPTY_STATEMENT)
        self.assertIsNone(driver.connect_kwargs)

    def test_the_connection_is_closed_even_when_the_statement_raises(self):
        class _Boom(Cursor):
            def execute(self, sql, params=None):
                raise ProgrammingError('syntax error at or near "selec"', pgcode='42601')

        backend, _driver, conn, _cur = self._backend(cursor=_Boom())
        with self.assertRaises(errors.DatabaseError):
            backend.run_sql('selec 1')
        self.assertTrue(conn.closed)


class DriverErrorsBecomeSentences(unittest.TestCase):
    """What the driver says is classified BEFORE any of its text passes through. A
    connection-phase failure names the host, the port and the user in its first line, and
    that line used to reach the run panel on both planes (bughunter F3, live run 39)."""

    def _connect_failing(self, exc):
        driver = FakePostgres(None)

        def connect(**kw):
            raise exc

        driver.connect = connect
        patcher = mock.patch.object(postgres, '_driver', lambda: driver)
        patcher.start()
        self.addCleanup(patcher.stop)
        return live.LiveDatabaseBackend(CFG, SECRETS)

    def _query_failing(self, exc, **call):
        class _Boom(Cursor):
            def execute(self, sql, params=None):
                raise exc

        conn = Conn(_Boom())
        driver = FakePostgres(conn)
        patcher = mock.patch.object(postgres, '_driver', lambda: driver)
        patcher.start()
        self.addCleanup(patcher.stop)
        backend = live.LiveDatabaseBackend(CFG, SECRETS)
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.fetch('select 1', **call)
        self.assertTrue(conn.closed)
        return str(raised.exception)

    def test_a_refused_password_names_neither_host_nor_port_nor_user(self):
        backend = self._connect_failing(
            OperationalError(
                'connection to server at "db.example" (10.0.0.9), port 5433 failed: '
                'FATAL:  password authentication failed for user "ro"'
            )
        )
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        text = str(raised.exception)
        self.assertEqual(text, live.SIGN_IN_REFUSED)
        for detail in ('db.example', '10.0.0.9', '5433', '"ro"'):
            self.assertNotIn(detail, text)

    def test_a_missing_database_is_named_as_such(self):
        backend = self._connect_failing(
            OperationalError(
                'connection to server at "db.example", port 5433 failed: '
                'FATAL:  database "app" does not exist'
            )
        )
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        self.assertEqual(str(raised.exception), live.NO_SUCH_DATABASE)

    def test_any_other_connection_failure_is_unreachable_and_says_no_more(self):
        for text in (
            'connection to server at "db.example", port 5433 failed: Connection refused',
            'timeout expired',
            'could not translate host name "db.example" to address: nodename nor servname provided',
        ):
            with self.subTest(text=text):
                backend = self._connect_failing(OperationalError(text))
                with self.assertRaises(errors.DatabaseError) as raised:
                    backend.run_sql('select 1')
                self.assertEqual(str(raised.exception), live.UNREACHABLE)

    def test_a_query_time_error_passes_its_first_line_it_has_only_sql_context(self):
        text = self._query_failing(
            ProgrammingError('syntax error at or near "SET"\nLINE 1: DECLARE …', pgcode='42601')
        )
        self.assertEqual(text, 'database error: syntax error at or near "SET"')

    def test_a_write_refused_by_the_read_only_session_passes_its_line(self):
        text = self._query_failing(
            OperationalError('cannot execute INSERT in a read-only transaction', pgcode='25006')
        )
        self.assertEqual(text, 'database error: cannot execute INSERT in a read-only transaction')

    def test_a_cut_statement_says_by_how_much(self):
        boom = OperationalError('canceling statement due to statement timeout', pgcode='57014')
        self.assertEqual(self._query_failing(boom), 'the statement exceeded 60 seconds')
        self.assertEqual(self._query_failing(boom, timeout_s=1), 'the statement exceeded 1 second')

    def test_a_connection_class_error_mid_query_is_unreachable(self):
        text = self._query_failing(
            OperationalError('server closed the connection unexpectedly', pgcode='08006')
        )
        self.assertEqual(text, live.UNREACHABLE)

    def test_a_client_side_error_names_only_its_type(self):
        self.assertEqual(
            self._query_failing(InterfaceError('cursor already closed')),
            'database error: InterfaceError',
        )


if __name__ == '__main__':
    unittest.main()
