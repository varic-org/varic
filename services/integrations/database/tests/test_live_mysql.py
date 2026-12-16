"""`LiveDatabaseBackend` against a REAL MySQL 8 or MariaDB — the feature, not the plumbing
(R385, R835). The same suite runs against either: point MYSQL_HOST/MYSQL_PORT at a MariaDB
and the two places the servers differ (below, `S['mariadb']`) assert MariaDB's answer.

Run from services/ (a server: `docker compose up -d mysql`, or MYSQL_HOST/MYSQL_PORT):
    python -m unittest integrations.database.tests.test_live_mysql -v

`test_mysql.py` proves what the engine asks PyMySQL to do; only a real server proves that the
derived-table wrap actually refuses everything but a row-returning statement — a CALL of a
procedure that commits and writes through its own transaction, `SELECT … INTO OUTFILE`,
`FLUSH TABLES`, `START TRANSACTION READ WRITE`, every write shape, every multi-statement
escape — while a CTE, a UNION, a trailing `;` and a trailing comment still return rows; that
`run_write` actually commits so a SECOND connection sees it; that the row cap holds over real
rows; and that a wrong password is refused with a sentence (BUILDING_SMART_FEATURES R1). Case
for case the Postgres module's proof, `test_live_postgres.py`.

REAL INFRA, so this module is NOT in `test_gate.py`'s discovered suites (excluded by name,
like the Postgres one) and IS a hand-written line in `infra/scripts/preflight.sh` — the one
live gate that SKIPS, with its reason, when nothing answers: there is no `initdb` for MySQL.
"""

import time
import unittest

from integrations.database import _mysql_harness, errors, live
from integrations.database.live import LiveDatabaseBackend

S = {}
# 1000 × 1000 × 1000 rows to count: enough work that MAX_EXECUTION_TIME cuts it, where
# SLEEP() would merely return 1 when interrupted and let the SELECT finish on time.
_SLOW = (
    'WITH RECURSIVE g(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM g WHERE n < 1000) '
    'SELECT COUNT(*) AS n FROM g a, g b, g c'
)
# Two procedures that WROTE rows under the read-only transaction before the wrap (bughunter,
# live): a body manages its own transaction, and CALL is not a write the transaction sees.
_PROCEDURES = {
    'integrations_writes': (
        'COMMIT; START TRANSACTION READ WRITE; '
        "INSERT INTO integrations_things (name) VALUES ('via-procedure'); COMMIT;"
    ),
    'integrations_flips': (
        'COMMIT; SET SESSION transaction_read_only = 0; START TRANSACTION; '
        "INSERT INTO integrations_things (name) VALUES ('via-procedure'); COMMIT;"
    ),
}
_SYNTAX_REFUSED = 'database error: You have an error in your SQL syntax'


def setUpModule():
    try:
        import pymysql  # noqa: F401
    except ImportError:
        raise AssertionError(
            'integrations mysql gate: pymysql missing — pip install "PyMySQL>=1.1" '
            '(services/backend/requirements.txt)'
        )
    S['server'] = _mysql_harness.start()
    admin = _backend()
    try:
        version = admin.run_sql('SELECT VERSION() AS v')[0]['v']
    except errors.DatabaseError:
        version = ''  # the sign-in message below says why
    S['mariadb'] = 'MariaDB' in version
    try:
        admin.run_write('DROP TABLE IF EXISTS integrations_things')
    except errors.DatabaseError as exc:
        # A server answered but would not have us: the one failure whose fix is a setting.
        raise AssertionError(
            f'integrations mysql gate: {exc} — the MySQL on '
            f'{S["server"]["host"]}:{S["server"]["port"]} was started with another root '
            'password; set MYSQL_ROOT_PASSWORD in the root .env to it (or export '
            'MYSQL_PASSWORD), or `docker compose up -d mysql` for the compose one'
        ) from exc
    admin.run_write(
        'CREATE TABLE integrations_things '
        '(id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(64) NOT NULL)'
    )
    admin.run_write(
        'INSERT INTO integrations_things (name) '
        'WITH RECURSIVE g(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM g WHERE n < 600) '
        "SELECT CONCAT('thing-', n) FROM g"
    )
    for name, body in _PROCEDURES.items():
        admin.run_write(f'DROP PROCEDURE IF EXISTS {name}')
        admin.run_write(f'CREATE PROCEDURE {name}() BEGIN {body} END')


def tearDownModule():
    if S.get('server'):
        admin = _backend()
        admin.run_write('DROP TABLE IF EXISTS integrations_things')
        for name in _PROCEDURES:
            admin.run_write(f'DROP PROCEDURE IF EXISTS {name}')


def _backend(**over):
    cfg = {
        'engine': 'mysql',
        'host': S['server']['host'],
        'port': S['server']['port'],
        'database': S['server']['database'],
        'user': S['server']['user'],
    }
    secrets = {'password': S['server']['password']}
    for k, v in over.items():
        (secrets if k == 'password' else cfg)[k] = v
    return LiveDatabaseBackend(cfg, secrets)


def _count(where):
    return _backend().run_sql(f'SELECT COUNT(*) AS n FROM integrations_things WHERE {where}')


class RealMySQL(unittest.TestCase):
    def test_a_read_only_query_returns_dict_rows(self):
        rows = _backend().run_sql('SELECT id, name FROM integrations_things ORDER BY id LIMIT 2')
        self.assertEqual(rows, [{'id': 1, 'name': 'thing-1'}, {'id': 2, 'name': 'thing-2'}])

    def test_rows_are_capped_at_500_by_the_backend_not_the_query(self):
        rows = _backend().run_sql('SELECT id FROM integrations_things')
        self.assertEqual(len(rows), 500)

    def test_a_write_under_read_only_is_refused_by_the_server_and_nothing_lands(self):
        # Refused by the PARSER now (an INSERT does not fit the derived-table wrap), before
        # the READ ONLY transaction ever sees it.
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql(
                "INSERT INTO integrations_things (name) VALUES ('smuggled')", read_only=True
            )
        self.assertTrue(str(raised.exception).startswith(_SYNTAX_REFUSED), raised.exception)
        self.assertEqual(_count("name = 'smuggled'"), [{'n': 0}])

    def test_run_write_commits_and_reports_the_rowcount(self):
        result = _backend().run_write(
            "UPDATE integrations_things SET name = 'renamed' WHERE id IN (598, 599, 600)"
        )
        self.assertEqual(result, {'rowcount': 3})
        # A SECOND connection sees it: the commit is real, not a session-local view.
        self.assertEqual(_count("name = 'renamed'"), [{'n': 3}])

    def test_a_blank_host_refuses_without_dialling(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend(host='').run_sql('SELECT 1')
        self.assertIn('no host', str(raised.exception))

    def test_a_wrong_password_fails_with_a_sentence_that_names_no_connection_detail(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend(password='not-the-password').run_sql('SELECT 1')
        text = str(raised.exception)
        self.assertEqual(text, live.SIGN_IN_REFUSED)
        # MySQL's own line is "Access denied for user 'x'@'host' (using password: YES)";
        # none of it may reach a run panel (bughunter F3).
        for detail in (
            'not-the-password',
            S['server']['host'],
            S['server']['port'],
            S['server']['user'],
        ):
            self.assertNotIn(detail, text)

    def test_a_database_that_does_not_exist_is_named_as_such(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend(database='no_such_db_here').run_sql('SELECT 1')
        self.assertEqual(str(raised.exception), live.NO_SUCH_DATABASE)

    def test_a_closed_port_is_unreachable_and_says_no_more(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend(port='1').run_sql('SELECT 1')
        self.assertEqual(str(raised.exception), live.UNREACHABLE)

    # ── the read-only guard cannot be flipped from inside the SQL string (bughunter F1) ──
    # A multi-statement string is a syntax error whole — CLIENT.MULTI_STATEMENTS is never
    # requested — so every escape that carries a write dies at the parser.
    _ESCAPES = {
        'SET TRANSACTION first': (
            "SET TRANSACTION READ WRITE; INSERT INTO integrations_things (name) VALUES ('n1')"
        ),
        'SET transaction_read_only': (
            'SET SESSION transaction_read_only = 0; '
            "INSERT INTO integrations_things (name) VALUES ('n2')"
        ),
        'START TRANSACTION READ WRITE .. COMMIT': (
            'START TRANSACTION READ WRITE; '
            "INSERT INTO integrations_things (name) VALUES ('n4'); COMMIT"
        ),
        'SELECT then SET then write': (
            'SELECT 1; SET TRANSACTION READ WRITE; '
            "INSERT INTO integrations_things (name) VALUES ('n9')"
        ),
    }

    def test_no_multi_statement_string_escapes_the_read_only_session(self):
        for name, sql in self._ESCAPES.items():
            with self.subTest(escape=name):
                with self.assertRaises(errors.DatabaseError):
                    _backend().run_sql(sql, read_only=True)
        self.assertEqual(_count("name IN ('n1', 'n2', 'n4', 'n9')"), [{'n': 0}])

    # ── the read-only guard is the STATEMENT SHAPE: `SELECT * FROM (<sql>) AS varic_ro` ──
    # Only a row-returning statement parses inside a derived table. The server's parser
    # refuses the rest (1064) — the generic sentence, deliberately: 1064 is also what a typo
    # raises, and "a query step runs read-only" would lie about a typo.
    def test_a_lone_start_transaction_read_write_is_a_syntax_error_inside_the_wrap_since_1064_is_also_a_typo(
        self,
    ):
        # Before the wrap this was the one statement MySQL let through (it replaced the
        # read-only transaction with a fresh READ WRITE one).
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().fetch('START TRANSACTION READ WRITE', read_only=True)
        self.assertTrue(str(raised.exception).startswith(_SYNTAX_REFUSED), raised.exception)
        self.assertEqual(_count('id > 600'), [{'n': 0}])

    def test_a_procedure_that_commits_and_writes_through_its_own_transaction_is_refused(self):
        # CALL is not a write the READ ONLY transaction sees: both bodies landed a row
        # before the wrap. Inside the derived table CALL does not parse.
        for name in _PROCEDURES:
            with self.subTest(procedure=name):
                with self.assertRaises(errors.DatabaseError) as raised:
                    _backend().run_sql(f'CALL {name}()', read_only=True)
                self.assertTrue(str(raised.exception).startswith(_SYNTAX_REFUSED))
        self.assertEqual(_count("name = 'via-procedure'"), [{'n': 0}])

    def test_select_into_outfile_is_refused_and_writes_no_file_on_the_host(self):
        # A write the transaction never saw: a file on the DB host. `secure_file_priv`
        # points at this directory on the compose server, so the path is one the server
        # WOULD write; 3954 (INTO inside a subquery) is the wrap's refusal, and LOAD_FILE
        # answers NULL for a file that is not there. MariaDB's parser refuses INTO inside a
        # derived table outright: 1064, the generic sentence.
        path = f'/var/lib/mysql-files/varic_ro_probe_{int(time.time() * 1000)}'
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql(f"SELECT 1 INTO OUTFILE '{path}'", read_only=True)
        if S['mariadb']:
            self.assertTrue(str(raised.exception).startswith(_SYNTAX_REFUSED), raised.exception)
        else:
            self.assertEqual(str(raised.exception), live.READ_ONLY_REFUSED)
        self.assertEqual(_backend().run_sql(f"SELECT LOAD_FILE('{path}') AS f"), [{'f': None}])

    def test_every_statement_that_returns_no_rows_is_refused_by_the_parser_and_changes_nothing(
        self,
    ):
        for name, sql in {
            'SET TRANSACTION READ WRITE': 'SET TRANSACTION READ WRITE',
            'SET transaction_read_only': 'SET SESSION transaction_read_only = 0',
            'FLUSH TABLES': 'FLUSH TABLES',
            'LOCK TABLES': 'LOCK TABLES integrations_things WRITE',
            'DO': 'DO 1',
            'XA': "XA START 'varic'",
            'HANDLER': 'HANDLER integrations_things OPEN',
            'INSERT': "INSERT INTO integrations_things (name) VALUES ('w')",
            'UPDATE': "UPDATE integrations_things SET name = 'w' WHERE id = 1",
            'DELETE': 'DELETE FROM integrations_things WHERE id = 1',
            'CREATE TABLE': 'CREATE TABLE integrations_n5 (x INT)',
            'CREATE TEMPORARY TABLE': 'CREATE TEMPORARY TABLE integrations_n6 (x INT)',
            'INSERT .. SELECT': (
                'INSERT INTO integrations_things (name) SELECT name FROM integrations_things'
            ),
        }.items():
            with self.subTest(statement=name):
                with self.assertRaises(errors.DatabaseError) as raised:
                    _backend().run_sql(sql, read_only=True)
                self.assertTrue(str(raised.exception).startswith(_SYNTAX_REFUSED))
        self.assertEqual(_count("name = 'w' OR id > 600"), [{'n': 0}])
        self.assertEqual(_count('id = 1'), [{'n': 1}])
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql('SELECT * FROM integrations_n5')
        self.assertIn("doesn't exist", str(raised.exception))

    def test_a_locking_read_parses_inside_the_wrap_and_the_transaction_refuses_it(self):
        # The one write shape the derived table admits — so 1792 is still load-bearing.
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql('SELECT id FROM integrations_things FOR UPDATE', read_only=True)
        self.assertEqual(str(raised.exception), live.READ_ONLY_REFUSED)

    def test_mariadbs_own_write_shapes_are_refused_and_change_nothing(self):
        # Row-returning writes MySQL lacks: `… RETURNING` does not parse inside the wrap;
        # NEXTVAL/SETVAL do, and advance a sequence — the READ ONLY transaction's 1792.
        if not S['mariadb']:
            self.skipTest('MariaDB-only statements')
        admin = _backend()
        admin.run_write('CREATE OR REPLACE SEQUENCE integrations_seq')
        self.addCleanup(lambda: _backend().run_write('DROP SEQUENCE IF EXISTS integrations_seq'))
        for sql, sentence in (
            ('DELETE FROM integrations_things WHERE id = 1 RETURNING id', None),
            ("INSERT INTO integrations_things (name) VALUES ('w') RETURNING id", None),
            ("REPLACE INTO integrations_things (id, name) VALUES (1, 'w') RETURNING id", None),
            ('SELECT NEXTVAL(integrations_seq) AS n', live.READ_ONLY_REFUSED),
            ('SELECT SETVAL(integrations_seq, 100) AS n', live.READ_ONLY_REFUSED),
        ):
            with self.subTest(sql=sql):
                with self.assertRaises(errors.DatabaseError) as raised:
                    _backend().run_sql(sql, read_only=True)
                text = str(raised.exception)
                self.assertTrue(text == sentence if sentence else text.startswith(_SYNTAX_REFUSED))
        self.assertEqual(_count("name = 'w' OR id > 600"), [{'n': 0}])
        self.assertEqual(_count("id = 1 AND name = 'thing-1'"), [{'n': 1}])
        got = _backend().fetch('SELECT NEXTVAL(integrations_seq) AS n', read_only=False)
        self.assertEqual(got['rows'], [{'n': 1}])

    def test_show_and_explain_need_the_read_only_switch_off_and_run_with_it_off(self):
        # R383 accepts that SHOW-style statements do not run read-only; opting out is the
        # documented door, and that path sends the SQL verbatim.
        for sql in ('SHOW TABLES', 'EXPLAIN SELECT 1'):
            with self.subTest(sql=sql):
                with self.assertRaises(errors.DatabaseError) as raised:
                    _backend().fetch(sql, read_only=True)
                self.assertTrue(str(raised.exception).startswith(_SYNTAX_REFUSED))
                got = _backend().fetch(sql, read_only=False)
                self.assertTrue(got['rows'], got)
                self.assertFalse(got['read_only'])

    def test_two_columns_sharing_a_name_say_to_alias_one_and_the_alias_works(self):
        # Unwrapped, the second `id` silently overwrote the first in the dict row; the
        # derived table refuses it (1060), so the sentence says what to do.
        both = 'SELECT a.id, b.id{} FROM integrations_things a JOIN integrations_things b ON a.id = b.id LIMIT 1'
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql(both.format(''), read_only=True)
        self.assertEqual(str(raised.exception), live.DUPLICATE_COLUMN)
        self.assertEqual(_backend().run_sql(both.format(' AS other')), [{'id': 1, 'other': 1}])

    def test_a_cte_a_union_a_trailing_semicolon_a_trailing_comment_and_a_literal_semicolon_all_return_rows(
        self,
    ):
        for name, sql, rows in (
            ('CTE', 'WITH g AS (SELECT 7 AS n) SELECT n FROM g', [{'n': 7}]),
            ('UNION', 'SELECT 1 AS n UNION SELECT 2', [{'n': 1}, {'n': 2}]),
            ('trailing ; and whitespace', 'SELECT 1 AS one ;  \n', [{'one': 1}]),
            ('trailing comment', 'SELECT 1 AS one -- done', [{'one': 1}]),
            ('; in a literal', "SELECT ';' AS s", [{'s': ';'}]),
        ):
            with self.subTest(shape=name):
                self.assertEqual(_backend().run_sql(sql, read_only=True), rows)

    def test_a_user_without_the_privilege_is_refused_by_a_sentence_that_names_nobody(self):
        # 1044 (no access to the named database) fires at connect; 1142 (no SELECT on a
        # table) at query time. MySQL's own lines name `'user'@'client host'` — the runner's
        # own address — and the database; none of it may reach a run panel (bughunter F3).
        admin = _backend()
        admin.run_write("DROP USER IF EXISTS 'integrations_limited'@'%'")
        admin.run_write("CREATE USER 'integrations_limited'@'%' IDENTIFIED BY 'limited-pw'")
        self.addCleanup(
            lambda: _backend().run_write("DROP USER IF EXISTS 'integrations_limited'@'%'")
        )
        db = S['server']['database']
        for name, kw, sql in (
            ('1044 at connect', {}, 'SELECT 1'),
            ('1142 at query', {'database': None}, f'SELECT * FROM {db}.integrations_things'),
        ):
            with self.subTest(case=name):
                with self.assertRaises(errors.DatabaseError) as raised:
                    _backend(user='integrations_limited', password='limited-pw', **kw).run_sql(sql)
                text = str(raised.exception)
                self.assertEqual(text, live.NO_PRIVILEGE)
                for detail in ('integrations_limited', 'limited-pw', '@', db, S['server']['host']):
                    self.assertNotIn(detail, text)

    def test_a_query_over_a_huge_result_returns_the_cap_without_draining_the_rest(self):
        # 1e9 rows offered, 500 wanted. The cap is the SERVER'S (`sql_select_limit`), so the
        # unbuffered cursor has nothing left to drain on close: this used to spend the whole
        # statement timeout reading and discarding rows before the 500 in hand came back.
        started = time.monotonic()
        got = _backend().fetch(
            'WITH RECURSIVE g(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM g WHERE n < 1000) '
            'SELECT a.n FROM g a, g b, g c',
            timeout_s=20,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(len(got['rows']), 500)
        self.assertLess(elapsed, 10, f'{elapsed:.1f}s: the rest of the result was drained')

    def test_a_query_time_error_keeps_its_sql_context_only(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql('SELECT * FROM integrations_nope')
        text = str(raised.exception)
        self.assertTrue(text.startswith("database error: Table '"), text)
        self.assertNotIn(S['server']['host'], text)

    def test_fetch_reports_the_path_it_ran(self):
        got = _backend().fetch('SELECT 1 AS one', read_only=True)
        self.assertEqual(got, {'rows': [{'one': 1}], 'read_only': True})
        got = _backend().fetch('SELECT 1 AS one', read_only=False)
        self.assertEqual(got, {'rows': [{'one': 1}], 'read_only': False})

    # ── a statement cannot run for ever (bughunter F5) ──
    def test_a_statement_past_its_timeout_is_cut_and_says_by_how_much(self):
        # The server's cut: MySQL's 3024 (MAX_EXECUTION_TIME, SELECT only), MariaDB's 1969
        # (max_statement_time, every statement).
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().fetch(_SLOW, timeout_s=1)
        self.assertEqual(str(raised.exception), 'the statement exceeded 1 second')

    def test_a_write_past_its_timeout_is_cut_too(self):
        # MySQL: NOT a SELECT, so the server never times it — the client's read_timeout is
        # the cut. MariaDB: the server's max_statement_time cuts the write itself and nothing
        # lands. (Not `DO SLEEP` there: MariaDB ends an interrupted DO as a success.)
        if not S['mariadb']:
            sql = 'DO SLEEP(4)'
        else:
            sql = f"INSERT INTO integrations_things (name) SELECT 'slow' FROM ({_SLOW}) s"
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_write(sql, timeout_s=1)
        self.assertEqual(str(raised.exception), 'the statement exceeded 1 second')
        self.assertEqual(_count("name = 'slow'"), [{'n': 0}])


if __name__ == '__main__':
    unittest.main()
