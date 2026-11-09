"""The two halves `test_chat_tool.py` does not pin: THE 200-ROW CAP with its true count,
and THE ACCOUNT a turn's databases leave behind (GENERAL_CHAT_SPLIT Phase 3 — R410).

Run from services/:
    python -m unittest integrations.database.tests.test_chat_tool_account -v

The cap is the whole reason this file exists. A model handed the first 200 rows of 5,318
with nothing saying so will count them and report 200 as the answer — so what is asserted
is not that the list is short, but that the number beside it is the TRUE one and that
getting it cost a SECOND READ-ONLY transaction and no commit.

Same hermetic driver as its sibling (`_fakes.FakePostgres`): one `Conn` answers every
`connect()`, so `commits` / `rollbacks` count the whole turn rather than one statement.
"""

import unittest
from unittest import mock

from integrations.database import chat_tool, postgres
from integrations.database._fakes import Conn, FakePostgres

CFG = {'engine': 'postgres', 'host': 'db.example', 'database': 'app', 'user': 'ro'}

WIDE = [{'id': n, 'name': f'row-{n}'} for n in range(chat_tool.ROW_CAP)]


def _row(name='app db', rid=1, integration='database', enabled=True):
    return {
        'id': rid,
        'name': name,
        'integration': integration,
        'public_config': CFG,
        'enabled': enabled,
        'secret_config': {'password': 'hunter2'},
    }


class _Scripted:
    """One cursor answering a SCRIPTED sequence of statements, so the row fetch and the
    count that follows it can return different things. `executed` is the whole sequence in
    order, which is what says whether a second statement ran at all."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.description = ('id',)
        self.rowcount = 0
        self.executed = []
        self.fetched = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.executed.append(sql)

    def fetchmany(self, n):
        self.fetched.append(n)
        return [dict(r) for r in (self.answers.pop(0) if self.answers else [])]


class _Base(unittest.TestCase):
    answers = ()

    def setUp(self):
        self.cursor = _Scripted(self.answers)
        self.conn = Conn(self.cursor)
        self.driver = FakePostgres(self.conn)
        patcher = mock.patch.object(postgres, '_driver', lambda: self.driver)
        patcher.start()
        self.addCleanup(patcher.stop)


class TheRowCap(_Base):
    answers = (WIDE, [{'varic_total': 5318}])

    def test_a_full_page_is_reported_with_the_true_total_not_its_own_length(self):
        text = chat_tool.query_database([_row()], 'app db', 'select id, name from events')
        self.assertIn(f'showing {chat_tool.ROW_CAP} of 5318 rows', text)
        self.assertIn('5118 are NOT below', text, 'the model is told what it did not get')
        self.assertEqual(text.count('row-'), chat_tool.ROW_CAP, 'exactly the cap is rendered')

    def test_the_fetch_asks_the_engine_for_the_cap_and_no_more(self):
        chat_tool.query_database([_row()], 'app db', 'select 1')
        self.assertEqual(self.cursor.fetched[0], chat_tool.ROW_CAP)

    def test_the_count_is_a_second_read_only_transaction_that_also_never_commits(self):
        chat_tool.query_database([_row()], 'app db', 'select id from events')
        self.assertEqual(len(self.cursor.executed), 2, 'the count is one extra statement')
        self.assertIn('count(*)', self.cursor.executed[1])
        self.assertEqual(self.conn.commits, 0)
        self.assertEqual(self.conn.rollbacks, 2, 'both transactions are rolled back')
        self.assertEqual(self.conn.session, {'readonly': True, 'autocommit': False})


class TheRowCapWhenTheTotalCannotBeHad(_Base):
    # A statement the count cannot wrap answers nothing; the caller must still be honest
    # rather than quietly reporting the page length as the total.
    answers = (WIDE, [])

    def test_it_says_more_than_the_cap_rather_than_inventing_a_number(self):
        text = chat_tool.query_database([_row()], 'app db', 'show all')
        self.assertIn(f'MORE than {chat_tool.ROW_CAP}', text)
        self.assertNotIn(f'of {chat_tool.ROW_CAP} rows', text)


class AShortAnswerCostsOneStatement(_Base):
    answers = ([{'id': 1, 'name': 'a'}],)

    def test_under_the_cap_nothing_is_counted_twice(self):
        text = chat_tool.query_database([_row()], 'app db', 'select id, name from events')
        self.assertEqual(len(self.cursor.executed), 1, 'a short page needs no count')
        self.assertIn('1 row', text)
        self.assertEqual(self.conn.rollbacks, 1)


class TheAccount(_Base):
    answers = ([{'id': 1, 'name': 'a'}],)

    def setUp(self):
        super().setUp()
        self.db = chat_tool.Databases([_row(), _row('sentry', rid=2, integration='http')])

    def test_a_read_names_the_connection_and_says_it_was_read_only(self):
        self.db.run({'connection': 'app db', 'sql': 'select id, name from events'})
        self.assertEqual(self.db.names(), ['app db'])
        self.assertEqual(
            self.db.call_log(),
            [{'source': 'app db', 'tool': chat_tool.CALL_LABEL, 'ms': mock.ANY}],
        )
        self.assertIn('read-only', chat_tool.CALL_LABEL)

    def test_the_label_is_the_path_the_engine_RAN_not_the_one_asked_for(self):
        # `live.fetch` reports back which path it took; a row saying anything but the
        # read-only label would mean the guarantee did not hold, and the account would say
        # so rather than repeating the request.
        with mock.patch.object(
            chat_tool.LiveDatabaseBackend,
            'fetch',
            lambda *a, **k: {'rows': [], 'read_only': False},
        ):
            self.db.run({'connection': 'app db', 'sql': 'select 1'})
        self.assertEqual(self.db.call_log()[0]['tool'], 'query')

    def test_a_failed_read_is_unreached_with_its_reason_and_not_a_call(self):
        with mock.patch.object(
            chat_tool.LiveDatabaseBackend,
            'fetch',
            mock.Mock(side_effect=chat_tool.DatabaseError('could not reach the database')),
        ):
            text = self.db.run({'connection': 'app db', 'sql': 'select 1'})[0]
        self.assertIn('could not reach', text)
        self.assertEqual(self.db.names(), [], 'a database that did not answer was not used')
        self.assertEqual(
            self.db.unreached(), [{'name': 'app db', 'reason': 'could not reach the database'}]
        )
        self.assertEqual(self.db.call_log(), [], 'a call that ran nothing is not a call row')

    def test_an_unknown_connection_leaves_no_trace_at_all(self):
        self.db.run({'connection': 'nope', 'sql': 'select 1'})
        self.assertEqual(self.db.names(), [])
        self.assertEqual(self.db.unreached(), [])
        self.assertEqual(self.db.call_log(), [])

    def test_only_database_rows_are_offered_and_only_switched_on_ones(self):
        self.assertEqual([r['name'] for r in self.db.rows], ['app db'])
        self.assertTrue(self.db.any())
        off = chat_tool.Databases([_row(enabled=False)])
        self.assertFalse(off.any())
        self.assertIsNone(off.spec(), 'a project with no database is offered no tool')
        self.assertEqual(off.brief(), '')


if __name__ == '__main__':
    unittest.main()
