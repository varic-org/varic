"""`LiveDatabaseBackend` against a REAL Postgres — the feature, not the plumbing.

Run from services/:
    python -m unittest integrations.database.tests.test_live_postgres -v

`test_live.py` proves what the backend asks a driver to do; only a real server proves
that a read-only session actually refuses a write, that `run_write` actually commits so
a SECOND connection sees it, that the row cap holds over real rows, and that a wrong
password is refused with a sentence (BUILDING_SMART_FEATURES R1: a fake backend proves
plumbing, only a real Postgres proves the feature).

REAL INFRA, so this module is NOT in `test_gate.py`'s discovered suites (excluded by name,
like the browser gates) and IS a hand-written line in `infra/scripts/preflight.sh`. Deps are
a HARD gate: no server and no `initdb` go RED with a hint, never a silent skip.
"""

import unittest

from integrations.database import _pg_harness, errors, live
from integrations.database.live import LiveDatabaseBackend

S = {}


def setUpModule():
    try:
        import psycopg2  # noqa: F401
    except ImportError:
        raise AssertionError(
            'integrations postgres gate: psycopg2 missing — pip install "psycopg2-binary>=2.9.9" '
            '(services/backend/requirements.txt)'
        )
    S['server'] = _pg_harness.start()
    admin = _backend()
    admin.run_write('DROP TABLE IF EXISTS integrations_things')
    admin.run_write('CREATE TABLE integrations_things (id serial PRIMARY KEY, name text NOT NULL)')
    admin.run_write(
        "INSERT INTO integrations_things (name) SELECT 'thing-' || g FROM generate_series(1, 600) g"
    )


def tearDownModule():
    if S.get('server'):
        _backend().run_write('DROP TABLE IF EXISTS integrations_things')


def _backend(**over):
    cfg = {
        'engine': 'postgres',
        'host': S['server']['host'],
        'port': S['server']['port'],
        'database': S['server']['database'],
        'user': S['server']['user'],
    }
    secrets = {'password': S['server']['password']}
    for k, v in over.items():
        (secrets if k == 'password' else cfg)[k] = v
    return LiveDatabaseBackend(cfg, secrets)


class RealPostgres(unittest.TestCase):
    def test_a_read_only_query_returns_dict_rows(self):
        rows = _backend().run_sql('SELECT id, name FROM integrations_things ORDER BY id LIMIT 2')
        self.assertEqual(rows, [{'id': 1, 'name': 'thing-1'}, {'id': 2, 'name': 'thing-2'}])

    def test_rows_are_capped_at_500_by_the_backend_not_the_query(self):
        rows = _backend().run_sql('SELECT id FROM integrations_things')
        self.assertEqual(len(rows), 500)

    def test_a_write_under_read_only_is_refused_by_the_server_and_nothing_lands(self):
        # Refused at DECLARE — a cursor cannot be declared over an INSERT — which is before
        # the read-only transaction is even consulted; either way the server said no.
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql(
                "INSERT INTO integrations_things (name) VALUES ('smuggled')", read_only=True
            )
        self.assertTrue(str(raised.exception).startswith('database error: '), raised.exception)
        # and nothing landed
        rows = _backend().run_sql(
            "SELECT count(*) AS n FROM integrations_things WHERE name = 'smuggled'"
        )
        self.assertEqual(rows, [{'n': 0}])

    def test_run_write_commits_and_reports_the_rowcount(self):
        result = _backend().run_write(
            "UPDATE integrations_things SET name = 'renamed' WHERE id IN (598, 599, 600)"
        )
        self.assertEqual(result, {'rowcount': 3})
        # A SECOND connection sees it: the commit is real, not a session-local view.
        rows = _backend().run_sql(
            "SELECT count(*) AS n FROM integrations_things WHERE name = 'renamed'"
        )
        self.assertEqual(rows, [{'n': 3}])

    def test_a_blank_host_refuses_without_dialling(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend(host='').run_sql('SELECT 1')
        self.assertIn('no host', str(raised.exception))

    def test_a_wrong_password_fails_with_a_sentence_that_names_no_connection_detail(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend(password='not-the-password').run_sql('SELECT 1')
        text = str(raised.exception)
        self.assertEqual(text, live.SIGN_IN_REFUSED)
        # The driver's own line carries the host, the port and the user; none may reach a
        # run panel (bughunter F3, live run 39).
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
    # `set_session(readonly=True)` alone is a DEFAULT the simple-query protocol lets a
    # multi-statement string override (live runs 57/59/61). The SQL now runs as a server-
    # side cursor inside a transaction that is always rolled back, so every escape is a
    # syntax error at DECLARE, a read-write-mode-after-query refusal, or a refused write.
    _ESCAPES = {
        'SET TRANSACTION first': (
            'SET TRANSACTION READ WRITE; CREATE TEMP TABLE n1(x int); '
            'INSERT INTO n1 VALUES (1) RETURNING x'
        ),
        'SET transaction_read_only': (
            'SET transaction_read_only = off; CREATE TEMP TABLE n2(x int); '
            'INSERT INTO n2 VALUES (2) RETURNING x'
        ),
        'BEGIN READ WRITE .. COMMIT': (
            'BEGIN READ WRITE; CREATE TEMP TABLE n4(x int); INSERT INTO n4 VALUES (4); '
            'COMMIT; SELECT x FROM n4'
        ),
        'SELECT then SET then write': (
            'SELECT 1; SET TRANSACTION READ WRITE; CREATE TEMP TABLE n9(x int); '
            'INSERT INTO n9 VALUES (9) RETURNING x'
        ),
    }

    def test_no_multi_statement_string_escapes_the_read_only_session(self):
        for name, sql in self._ESCAPES.items():
            with self.subTest(escape=name):
                with self.assertRaises(errors.DatabaseError):
                    _backend().run_sql(sql, read_only=True)

    def test_a_data_modifying_cte_is_refused_under_read_only(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_sql(
                "WITH i AS (INSERT INTO integrations_things (name) VALUES ('cte') RETURNING id) "
                'SELECT * FROM i',
                read_only=True,
            )
        self.assertIn('data-modifying', str(raised.exception))
        rows = _backend().run_sql(
            "SELECT count(*) AS n FROM integrations_things WHERE name = 'cte'"
        )
        self.assertEqual(rows, [{'n': 0}])

    def test_fetch_reports_the_path_it_ran(self):
        got = _backend().fetch('SELECT 1 AS one', read_only=True)
        self.assertEqual(got, {'rows': [{'one': 1}], 'read_only': True})
        got = _backend().fetch('SELECT 1 AS one', read_only=False)
        self.assertEqual(got, {'rows': [{'one': 1}], 'read_only': False})

    # ── a statement cannot run for ever (bughunter F5) ──
    def test_a_statement_past_its_timeout_is_cut_and_says_by_how_much(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().fetch('SELECT pg_sleep(3)', timeout_s=1)
        self.assertEqual(str(raised.exception), 'the statement exceeded 1 second')

    def test_a_write_past_its_timeout_is_cut_too(self):
        with self.assertRaises(errors.DatabaseError) as raised:
            _backend().run_write('SELECT pg_sleep(3)', timeout_s=1)
        self.assertEqual(str(raised.exception), 'the statement exceeded 1 second')


if __name__ == '__main__':
    unittest.main()
