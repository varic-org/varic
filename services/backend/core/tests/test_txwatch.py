"""`core.txwatch`: a transaction held too long is named, once, with where it is.

    infra/scripts/backend_tests_sqlite.sh core.tests.test_txwatch

No sleeps and no watch thread: `overdue` takes the time, `report` takes the frames.
"""

import sys
import threading
from unittest import mock, skipUnless

from django.core.exceptions import ImproperlyConfigured
from django.db import connection, transaction
from django.test import SimpleTestCase, tag

from .. import txwatch


@tag('desktop')
class Overdue(SimpleTestCase):
    def test_a_hold_is_reported_at_the_threshold_and_only_once(self):
        held = {1: [100.0, False], 2: [101.5, False]}
        self.assertEqual(txwatch.overdue(101.9, held), [])
        self.assertEqual(txwatch.overdue(102.0, held), [(1, 2.0)])
        self.assertEqual(txwatch.overdue(103.0, held), [])  # 1 already reported, 2 at 1.5s
        self.assertEqual(txwatch.overdue(140.0, held), [(2, 38.5)])

    def test_the_warning_carries_the_holders_stack_and_thread_name(self):
        def a_function_holding_the_lock():
            return sys._getframe()

        frame = a_function_holding_the_lock()
        with self.assertLogs('varic.txwatch', 'WARNING') as logs:
            txwatch.report([(7, 41.2)], {7: frame}, {7: 'varic-bg_0'})
        self.assertIn('open for 41.2s on thread varic-bg_0', logs.output[0])
        self.assertIn('a_function_holding_the_lock', logs.output[0])


@tag('desktop')
@skipUnless(connection.vendor == 'sqlite', 'start() refuses any other database')
class Installed(SimpleTestCase):
    """The real `atomic()` with the watch installed, its thread replaced by a no-op."""

    databases = {'default'}

    def setUp(self):
        with mock.patch.object(threading.Thread, 'start'):
            txwatch.start()
        self.addCleanup(txwatch.stop)

    def test_only_the_outermost_block_is_tracked_and_it_is_gone_on_exit(self):
        me = threading.get_ident()
        self.assertNotIn(me, txwatch._held)
        with transaction.atomic():
            since = txwatch._held[me][0]
            with transaction.atomic():
                self.assertEqual(txwatch._held[me][0], since)
            self.assertIn(me, txwatch._held)
        self.assertNotIn(me, txwatch._held)

    def test_a_block_that_raises_is_untracked_too_and_the_error_still_propagates(self):
        with self.assertRaises(ValueError), transaction.atomic():
            raise ValueError('boom')
        self.assertNotIn(threading.get_ident(), txwatch._held)

    def test_a_reported_hold_says_when_it_ended(self):
        with self.assertLogs('varic.txwatch', 'WARNING') as logs, transaction.atomic():
            txwatch._held[threading.get_ident()][1] = True
        self.assertIn('ended after', logs.output[0])

    def test_a_second_start_refuses(self):
        with self.assertRaises(RuntimeError):
            txwatch.start()

    def test_stop_puts_the_original_atomic_back(self):
        txwatch.stop()
        self.assertIsNot(transaction.Atomic.__enter__, txwatch._enter)
        with transaction.atomic():
            self.assertEqual(txwatch._held, {})
        with mock.patch.object(threading.Thread, 'start'):
            txwatch.start()  # so the cleanup's stop() has something to undo


class NotSqlite(SimpleTestCase):
    def test_it_refuses_any_database_but_sqlite(self):
        with (
            mock.patch.object(txwatch.connection, 'vendor', 'postgresql'),
            self.assertRaises(ImproperlyConfigured),
        ):
            txwatch.start()
        self.assertIsNone(txwatch._original)
