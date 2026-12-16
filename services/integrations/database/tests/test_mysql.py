"""`LiveDatabaseBackend` over the MySQL engine with a FAKE PyMySQL: what it asks the driver
to do, and what the driver's errors become.

Run from services/:
    python -m unittest integrations.database.tests.test_mysql -v

Plumbing only — the connect arguments and both timeouts, the session statements in order,
the derived-table wrap a read-only query runs as, the unbuffered cursor, the rollback, the
row cap, the sentence each error number becomes, and the sentence a machine with no driver
gets. The feature itself (a real MySQL refusing a
write inside the read-only transaction, a real COMMIT, a real refused password) is
`test_live_mysql.py`, against a server; a fake proves the wiring and nothing more.
"""

import sys
import unittest
from unittest import mock

from integrations.database import errors, live, mysql
from integrations.database._fakes import ROWS, Conn, Cursor, FakeMySQL

CFG = {'engine': 'mysql', 'host': 'db.example', 'port': '3307', 'database': 'app', 'user': 'ro'}
SECRETS = {'password': 'hunter2'}


class _MySQLError(Exception):
    """Shaped like a PyMySQL error: `args == (errno, message)`."""


class OperationalError(_MySQLError):
    pass


class ProgrammingError(_MySQLError):
    pass


class InterfaceError(_MySQLError):
    pass


def _patched(driver):
    return mock.patch.object(mysql, '_driver', lambda: driver)


class MySQLWiring(unittest.TestCase):
    def _backend(self, cfg=CFG, secrets=SECRETS, cursor=None):
        cursor = cursor or Cursor()
        conn = Conn(cursor)
        driver = FakeMySQL(conn)
        patcher = _patched(driver)
        patcher.start()
        self.addCleanup(patcher.stop)
        return live.LiveDatabaseBackend(cfg, secrets), driver, conn, cursor

    def test_connects_with_the_rows_config_its_secret_and_both_timeouts(self):
        backend, driver, _conn, _cur = self._backend()
        backend.run_sql('select 1')
        self.assertEqual(
            driver.connect_kwargs,
            {
                'host': 'db.example',
                'port': 3307,
                'database': 'app',
                'user': 'ro',
                'password': 'hunter2',
                'connect_timeout': 8,
                # one second past the server's MAX_EXECUTION_TIME, so the server's precise
                # cut (3024) is the one a query reports; the write's only cap
                'read_timeout': 61,
                'write_timeout': 61,
                'autocommit': False,
            },
        )

    def test_the_multi_statement_flag_is_never_requested(self):
        # CLIENT.MULTI_STATEMENTS is what would let `SET TRANSACTION READ WRITE; INSERT …`
        # through as two statements; PyMySQL's default client_flag does not carry it.
        backend, driver, _conn, _cur = self._backend()
        backend.run_sql('select 1')
        self.assertNotIn('client_flag', driver.connect_kwargs)

    def test_a_read_only_query_runs_inside_a_read_only_transaction_on_an_unbuffered_cursor(self):
        backend, driver, conn, cur = self._backend()
        backend.run_sql('select 1', read_only=True)
        self.assertEqual(
            cur.executed,
            [
                'SET SESSION MAX_EXECUTION_TIME=60000',
                'SET SESSION TRANSACTION READ ONLY',
                'START TRANSACTION READ ONLY',
                'SET SESSION sql_select_limit=500',
                'SELECT * FROM (select 1\n) AS varic_ro',
            ],
        )
        self.assertIs(conn.cursor_class, driver.cursors.SSDictCursor)
        self.assertEqual((conn.rollbacks, conn.commits), (1, 0))
        self.assertTrue(conn.closed)

    def test_an_opted_out_query_sets_the_timeout_and_the_cap_and_opens_no_transaction(self):
        backend, _driver, conn, cur = self._backend()
        backend.run_sql('select 1', read_only=False)
        self.assertEqual(
            cur.executed,
            [
                'SET SESSION MAX_EXECUTION_TIME=60000',
                'SET SESSION sql_select_limit=500',
                'select 1',
            ],
        )
        self.assertEqual((conn.rollbacks, conn.commits), (0, 0))

    def test_a_read_only_query_is_wrapped_as_a_derived_table_after_only_trailing_semicolons_go(
        self,
    ):
        # The wrap is the read-only guard's STATEMENT SHAPE (Postgres: `DECLARE … CURSOR FOR`):
        # only a row-returning statement parses inside it. Stripping is trailing whitespace
        # and `;` — normalisation, never parsing — and the `\n` before the close keeps a
        # trailing line comment from swallowing it. A `;` inside a literal is not trailing.
        for sql, wrapped in (
            ('select 1 ; ;\n', 'SELECT * FROM (select 1\n) AS varic_ro'),
            ("select ';' as s", "SELECT * FROM (select ';' as s\n) AS varic_ro"),
            ('select 1 -- done;', 'SELECT * FROM (select 1 -- done\n) AS varic_ro'),
        ):
            with self.subTest(sql=sql):
                backend, _driver, _conn, cur = self._backend()
                backend.fetch(sql, read_only=True)
                self.assertEqual(cur.executed[-1], wrapped)

    def test_an_opted_out_query_is_sent_verbatim(self):
        # SHOW/EXPLAIN cannot parse inside the wrap; the step's read-only switch off is
        # their documented door, so that path sends exactly what was typed.
        backend, _driver, _conn, cur = self._backend()
        backend.fetch('SHOW TABLES;', read_only=False)
        self.assertEqual(cur.executed[-1], 'SHOW TABLES;')

    def test_the_row_cap_is_the_servers_set_before_the_query_from_the_limit_asked(self):
        # `sql_select_limit` stops a SELECT with no LIMIT of its own at the cap, so the
        # unbuffered cursor never has a table's worth left to drain on close — which used to
        # run for as long as the statement timeout allowed before the rows in hand came back.
        backend, _driver, _conn, cur = self._backend()
        backend.fetch('select 1', limit=7)
        self.assertEqual(
            cur.executed[-2:],
            ['SET SESSION sql_select_limit=7', 'SELECT * FROM (select 1\n) AS varic_ro'],
        )
        self.assertEqual(cur.fetched, [7])

    def test_a_port_that_is_not_a_number_refuses_by_sentence_before_dialling(self):
        # The port field is free text on the form; `int('3307a')` used to surface as
        # "database error: ValueError".
        backend, driver, _conn, _cur = self._backend(cfg={**CFG, 'port': '3307a'})
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        self.assertEqual(str(raised.exception), live.BAD_PORT)
        self.assertIsNone(driver.connect_kwargs)
        backend, driver, _conn, _cur = self._backend(cfg={**CFG, 'port': ' 3307 '})
        backend.run_sql('select 1')
        self.assertEqual(driver.connect_kwargs['port'], 3307)

    def test_the_timeout_is_per_call_and_a_write_defaults_longer(self):
        backend, driver, _conn, cur = self._backend()
        backend.fetch('select 1', timeout_s=5)
        self.assertEqual(driver.connect_kwargs['read_timeout'], 6)
        self.assertEqual(cur.executed[0], 'SET SESSION MAX_EXECUTION_TIME=5000')
        backend.run_write('update t set x = 1')
        self.assertEqual(driver.connect_kwargs['read_timeout'], 301)
        self.assertIn('SET SESSION MAX_EXECUTION_TIME=300000', cur.executed)

    def test_the_statement_timeout_is_the_one_the_servers_own_version_string_names(self):
        # MariaDB has no MAX_EXECUTION_TIME: setting it was 1193 on EVERY call. Its
        # max_statement_time is seconds and times every statement, not only SELECT. The
        # handshake's version string decides — no extra round trip.
        for version, statement in (
            ('8.4.13', 'SET SESSION MAX_EXECUTION_TIME=5000'),
            ('8.0.40-0ubuntu0.22.04.1', 'SET SESSION MAX_EXECUTION_TIME=5000'),
            ('5.5.5-10.11.6-MariaDB-0+deb12u1', 'SET SESSION max_statement_time=5'),
            ('11.8.10-MariaDB-ubu2404', 'SET SESSION max_statement_time=5'),
        ):
            with self.subTest(version=version):
                cur = Cursor()
                patcher = _patched(FakeMySQL(Conn(cur, server_version=version)))
                patcher.start()
                self.addCleanup(patcher.stop)
                live.LiveDatabaseBackend(CFG, SECRETS).fetch('select 1', timeout_s=5)
                self.assertEqual(cur.executed[0], statement)
                self.assertEqual(
                    cur.executed[1:3],
                    ['SET SESSION TRANSACTION READ ONLY', 'START TRANSACTION READ ONLY'],
                )

    def test_rows_come_back_as_dicts_capped_at_500(self):
        backend, _driver, _conn, cur = self._backend()
        self.assertEqual(backend.run_sql('select id, name from t'), ROWS)
        self.assertEqual(cur.fetched, [500])

    def test_an_opted_out_statement_with_no_result_set_returns_no_rows(self):
        # Under read-only there is no such statement: the derived table always describes
        # columns or the server refuses it.
        backend, _driver, _conn, cur = self._backend(cursor=Cursor(description=False))
        self.assertEqual(backend.fetch('FLUSH TABLES', read_only=False)['rows'], [])
        self.assertEqual(cur.fetched, [])

    def test_run_write_commits_and_reports_the_rowcount(self):
        backend, _driver, conn, cur = self._backend(cursor=Cursor(rowcount=3))
        self.assertEqual(backend.run_write('update t set x = 1'), {'rowcount': 3})
        self.assertEqual((conn.commits, conn.rollbacks), (1, 0))
        self.assertNotIn('START TRANSACTION READ ONLY', cur.executed)
        self.assertTrue(conn.closed)

    def test_a_session_set_up_that_fails_closes_the_socket_it_opened(self):
        # The SET statements run inside `connect`, after the socket is open and before
        # `live.py` holds the connection — so the engine is the only one who can close it.
        class _Boom(Cursor):
            def execute(self, sql, params=None):
                raise OperationalError(1227, 'Access denied; you need the SUPER privilege')

        backend, _driver, conn, _cur = self._backend(cursor=_Boom())
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        self.assertTrue(str(raised.exception).startswith('database error: Access denied;'))
        self.assertTrue(conn.closed)

    def test_a_missing_driver_refuses_with_a_sentence(self):
        backend = live.LiveDatabaseBackend(CFG, SECRETS)
        with mock.patch.dict(sys.modules, {'pymysql': None, 'pymysql.cursors': None}):
            with self.assertRaises(errors.DatabaseError) as raised:
                backend.run_sql('select 1')
        self.assertEqual(str(raised.exception), mysql.DRIVER_MISSING)


class DriverErrorsBecomeSentences(unittest.TestCase):
    """Classified by MySQL's error number BEFORE any text passes through: 1045 names the
    user and the client host, 1049 the database, 2003 the server — none may reach a run
    panel (bughunter F3)."""

    def _failing(self, exc, timeout_s=60):
        class _Boom(Cursor):
            def execute(self, sql, params=None):
                if 'select 1' in sql:  # the session set-up succeeds; the query is what fails
                    raise exc
                super().execute(sql, params)

        conn = Conn(_Boom())
        patcher = _patched(FakeMySQL(conn))
        patcher.start()
        self.addCleanup(patcher.stop)
        with self.assertRaises(errors.DatabaseError) as raised:
            live.LiveDatabaseBackend(CFG, SECRETS).fetch('select 1', timeout_s=timeout_s)
        self.assertTrue(conn.closed)
        return str(raised.exception)

    def test_a_refused_sign_in_names_neither_user_nor_host(self):
        text = self._failing(
            OperationalError(1045, "Access denied for user 'ro'@'10.0.0.9' (using password: YES)")
        )
        self.assertEqual(text, live.SIGN_IN_REFUSED)
        for detail in ('ro', '10.0.0.9', 'password'):
            self.assertNotIn(detail, text)

    def test_a_missing_database_is_named_as_such(self):
        text = self._failing(OperationalError(1049, "Unknown database 'app'"))
        self.assertEqual(text, live.NO_SUCH_DATABASE)

    def test_the_server_not_answering_is_unreachable_and_says_no_more(self):
        for exc in (
            OperationalError(2003, "Can't connect to MySQL server on 'db.example' (refused)"),
            OperationalError(2005, "Unknown MySQL server host 'db.example' (8)"),
            OperationalError(2006, 'MySQL server has gone away'),
            OperationalError(2013, 'Lost connection to MySQL server during query'),
            TimeoutError('timed out'),
            OSError(61, 'Connection refused'),
        ):
            with self.subTest(exc=exc):
                self.assertEqual(self._failing(exc), live.UNREACHABLE)

    def test_a_cut_statement_says_by_how_much_whichever_side_cut_it(self):
        server = OperationalError(3024, 'Query execution was interrupted, maximum statement …')
        self.assertEqual(self._failing(server), 'the statement exceeded 60 seconds')
        self.assertEqual(self._failing(server, timeout_s=1), 'the statement exceeded 1 second')
        # MariaDB's max_statement_time cut
        maria = OperationalError(1969, 'Query execution was interrupted (max_statement_time …)')
        self.assertEqual(self._failing(maria), 'the statement exceeded 60 seconds')
        # the client's read_timeout — the write the server never times
        client = OperationalError(
            2013, 'Lost connection to MySQL server during query (The read operation timed out)'
        )
        self.assertEqual(self._failing(client, timeout_s=300), 'the statement exceeded 300 seconds')

    def test_a_privilege_the_user_lacks_names_neither_user_nor_client_host_nor_database(self):
        # 1044 fires at connect (no access to the named database) and at query time (another
        # database's table); 1142/1143/1370 at query time. Every one of them names
        # `'user'@'client host'` — the runner's own address — and 1044 the database too.
        for exc in (
            OperationalError(1044, "Access denied for user 'ro'@'10.0.0.9' to database 'app'"),
            ProgrammingError(
                1142, "SELECT command denied to user 'ro'@'10.0.0.9' for table 'jobs'"
            ),
            ProgrammingError(
                1143, "SELECT command denied to user 'ro'@'10.0.0.9' for column 'x' in table 'jobs'"
            ),
            ProgrammingError(
                1370, "execute command denied to user 'ro'@'10.0.0.9' for routine 'app.p'"
            ),
        ):
            with self.subTest(exc=exc):
                text = self._failing(exc)
                self.assertEqual(text, live.NO_PRIVILEGE)
                for detail in ('ro', '10.0.0.9', 'app', 'jobs'):
                    self.assertNotIn(detail, text)

    def test_a_host_the_server_will_not_admit_is_a_refused_sign_in(self):
        for exc in (
            OperationalError(
                1130, "Host '10.0.0.9' is not allowed to connect to this MySQL server"
            ),
            OperationalError(1129, "Host '10.0.0.9' is blocked because of many connection errors"),
        ):
            with self.subTest(exc=exc):
                text = self._failing(exc)
                self.assertEqual(text, live.SIGN_IN_REFUSED)
                self.assertNotIn('10.0.0.9', text)

    def test_a_write_or_a_mode_change_refused_by_the_read_only_transaction_says_so(self):
        # 1792: `SELECT … FOR UPDATE` parses inside the wrap and the transaction refuses it;
        # 3954: `SELECT … INTO OUTFILE/DUMPFILE/@var` — INTO cannot sit inside the wrap.
        for exc in (
            OperationalError(1792, 'Cannot execute statement in a READ ONLY transaction.'),
            OperationalError(1568, "Transaction characteristics can't be changed while …"),
            OperationalError(3954, 'Misplaced INTO clause, INTO is not allowed inside subqueries'),
        ):
            with self.subTest(exc=exc):
                self.assertEqual(self._failing(exc), live.READ_ONLY_REFUSED)

    def test_two_result_columns_sharing_a_name_say_to_alias_one_because_the_wrap_made_it_appear(
        self,
    ):
        # Unwrapped, `SELECT a.id, b.id …` silently collapsed to one key; as a derived table
        # MySQL refuses it (1060), so the sentence has to say what to do.
        text = self._failing(OperationalError(1060, "Duplicate column name 'id'"))
        self.assertEqual(text, live.DUPLICATE_COLUMN)

    def test_a_query_time_error_passes_its_first_line_it_has_only_sql_context(self):
        text = self._failing(
            ProgrammingError(1146, "Table 'app.jobs' doesn't exist\nmore driver detail")
        )
        self.assertEqual(text, "database error: Table 'app.jobs' doesn't exist")
        text = self._failing(ProgrammingError(1064, 'You have an error in your SQL syntax; …'))
        self.assertTrue(text.startswith('database error: You have an error'), text)

    def test_a_client_side_error_names_only_its_type(self):
        self.assertEqual(
            self._failing(RuntimeError('cursor already closed')), 'database error: RuntimeError'
        )


if __name__ == '__main__':
    unittest.main()
