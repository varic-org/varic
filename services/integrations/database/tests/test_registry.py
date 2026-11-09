"""The engine registry: one file per engine, discovered, never listed.

Run from services/:
    python -m unittest integrations.database.tests.test_registry -v

The shape — adding an engine means dropping a connector into the folder and nothing
else — is only true if nothing has to be appended anywhere. So the
pin is a module dropped into the package (through a monkeypatched `__path__`) showing up in
`engine_ids()` with no other edit, and an engine the registry does not know making the
backend refuse by sentence before any driver is touched.
"""

import os
import shutil
import sys
import tempfile
import textwrap
import threading
import unittest
from unittest import mock

import integrations.database as pkg
from integrations.catalog import describe
from integrations.database import (
    ENGINES,
    LiveDatabaseBackend,
    engine_for,
    engine_ids,
    errors,
    mysql,
    postgres,
    registry,
)
from integrations.database.base import driver_missing, unsupported_engine

from .test_nodes import SCRUB_WORDS

_FAKE = """
from integrations.database.base import Engine


def _never(*args, **kwargs):
    raise AssertionError('the fake engine is a registry fixture, never a driver')


ENGINE = Engine(
    id='fakedb', name='FakeDB', default_port=1, driver='fakedriver',
    connect=_never, fetch=_never, run_write=_never, refusal=_never,
)
"""


class Discovery(unittest.TestCase):
    def test_postgres_is_registered_from_its_own_file(self):
        self.assertIn('postgres', engine_ids())
        self.assertIs(engine_for('postgres'), postgres.ENGINE)
        self.assertEqual(engine_for('postgres').default_port, 5432)
        self.assertEqual(engine_for('postgres').driver, 'psycopg2')

    def test_mysql_is_the_second_engine_and_nothing_but_its_file_registered_it(self):
        # R385: an engine is one file. `mysql.py` was dropped in and no list anywhere grew.
        self.assertEqual(engine_ids(), ['mysql', 'postgres'])
        self.assertIs(engine_for('mysql'), mysql.ENGINE)
        self.assertEqual(
            (engine_for('mysql').name, engine_for('mysql').default_port), ('MySQL', 3306)
        )
        self.assertEqual(engine_for('mysql').driver, 'pymysql')

    def test_a_file_dropped_into_the_package_is_an_engine_with_no_list_to_edit(self):
        extra = tempfile.mkdtemp(prefix='integrations-engine-')
        self.addCleanup(shutil.rmtree, extra, ignore_errors=True)
        with open(os.path.join(extra, 'fakedb.py'), 'w', encoding='utf-8') as fh:
            fh.write(textwrap.dedent(_FAKE))
        self.addCleanup(sys.modules.pop, 'integrations.database.fakedb', None)
        with mock.patch.object(pkg, '__path__', [*pkg.__path__, extra]):
            self.assertIn('fakedb', engine_ids())
            self.assertEqual(engine_for('fakedb').name, 'FakeDB')
            self.assertEqual(ENGINES['fakedb'].driver, 'fakedriver')
            self.assertIn('postgres', engine_ids())
        self.assertNotIn('fakedb', engine_ids())
        self.assertNotIn('fakedb', ENGINES)

    def test_the_modules_around_the_engines_are_not_engines(self):
        for name in ('base', 'errors', 'live', 'nodes', 'registry'):
            self.assertNotIn(name, engine_ids())
            self.assertIsNone(engine_for(name))

    def test_every_engine_carries_the_whole_contract(self):
        self.assertTrue(engine_ids())
        for engine_id in engine_ids():
            engine = engine_for(engine_id)
            with self.subTest(engine=engine_id):
                self.assertEqual(engine.id, engine_id)
                self.assertTrue(engine.name)
                self.assertGreater(engine.default_port, 0)
                self.assertTrue(engine.driver)
                for fn in (engine.connect, engine.fetch, engine.run_write, engine.refusal):
                    self.assertTrue(callable(fn))

    def test_ids_are_sorted_so_the_catalog_is_stable(self):
        self.assertEqual(engine_ids(), sorted(engine_ids()))


class ABrokenFile(unittest.TestCase):
    """One file that will not import must not take the other engines — and with them the
    catalog both planes serve and every database step — down. Skipped, and NAMED."""

    def _extra(self, files):
        extra = tempfile.mkdtemp(prefix='integrations-broken-')
        self.addCleanup(shutil.rmtree, extra, ignore_errors=True)
        for name, src in files.items():
            with open(os.path.join(extra, name), 'w', encoding='utf-8') as fh:
                fh.write(textwrap.dedent(src))
            self.addCleanup(sys.modules.pop, f'integrations.database.{name[:-3]}', None)
        return mock.patch.object(pkg, '__path__', [*pkg.__path__, extra])

    def test_a_module_that_does_not_import_is_skipped_and_named_and_the_rest_still_register(self):
        with (
            self._extra(
                {
                    'broken.py': 'this is not python (\n',
                    'nodriver.py': 'import no_such_driver_xyz  # a driver imported at module level\n',
                    **{'fakedb.py': _FAKE},
                }
            ),
            self.assertLogs('integrations.discover', level='WARNING') as logs,
        ):
            ids = engine_ids()
            self.assertEqual(ids, ['fakedb', 'mysql', 'postgres'])
            named = '\n'.join(logs.output)
            self.assertIn('integrations.database.broken', named)
            self.assertIn('integrations.database.nodriver', named)
            self.assertIn('SyntaxError', named)
            self.assertIn('no_such_driver_xyz', named)
            # the catalog both planes serve still answers, with every good engine in it
            self.assertEqual([e['id'] for e in describe()['engines']], ids)
            # and a step on a good engine still finds it — the broken file is not its problem
            self.assertIs(engine_for('postgres'), postgres.ENGINE)


class ConcurrentScans(unittest.TestCase):
    """The desktop runs its routes on a threadpool and a workflow's database node beside them,
    so two scans overlap. A lookup that read the SHARED dict could land between another
    thread's clear and refill and answer None — a spurious "engine 'postgres' is not
    supported yet" on a row that is fine."""

    def test_the_dict_a_lookup_reads_is_its_own_scan_not_the_shared_one(self):
        found = registry.engines()
        ENGINES.clear()
        self.assertIn('postgres', found)
        self.assertIn('postgres', engine_ids())  # the shared dict is refilled by the next scan

    def test_a_lookup_never_answers_none_while_other_threads_rescan(self):
        interval = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)  # make the interleaving likely, not just possible
        self.addCleanup(sys.setswitchinterval, interval)
        misses = []
        stop = threading.Event()

        def churn():
            while not stop.is_set():
                engine_ids()

        def look():
            for _ in range(10000):
                if engine_for('postgres') is None:
                    misses.append(1)

        churners = [threading.Thread(target=churn) for _ in range(3)]
        lookers = [threading.Thread(target=look) for _ in range(2)]
        for t in churners + lookers:
            t.start()
        for t in lookers:
            t.join()
        stop.set()
        for t in churners:
            t.join()
        self.assertEqual(len(misses), 0, f'engine_for answered None {len(misses)} times')


class UnknownEngine(unittest.TestCase):
    def test_an_engine_the_registry_does_not_know_refuses_by_sentence_before_any_driver(self):
        backend = LiveDatabaseBackend({'engine': 'oracle', 'host': 'db.example'}, {'password': 'x'})
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        text = str(raised.exception)
        self.assertEqual(text, "engine 'oracle' is not supported yet (MySQL / Postgres only)")
        self.assertNotIn('db.example', text)

    def test_the_engine_refusals_name_no_word_the_scrubber_blanks(self):
        sentences = [unsupported_engine('x', [engine_for(i).name for i in engine_ids()])]
        for engine_id in engine_ids():
            engine = engine_for(engine_id)
            sentences.append(driver_missing(engine.name, engine.driver))
        for sentence in sentences:
            lowered = sentence.lower()
            for word in SCRUB_WORDS:
                self.assertNotIn(word, lowered, sentence)


if __name__ == '__main__':
    unittest.main()
