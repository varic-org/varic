"""The store on disk: an entry exists only once its marker is written, fills serialise, a
running setup's runtimes are never evicted, and a full store is a named stop (plan §1.11).

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_runtime_store -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from setup_core.runtimes import RuntimeStop
from setup_engine import runtime_store
from setup_engine.runtime_store import GB, Store


class _Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix='varic-store-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.store = Store(self.root, 'node_22', max_gb=1)

    def entry(self, tool, version, *, size_gb=0.0, used=0.0, slug='node_22'):
        store = Store(self.root, slug, max_gb=1)
        rel = os.path.join('mise', 'installs', tool, version)
        os.makedirs(os.path.join(store.dir, rel, 'bin'), exist_ok=True)
        store.mark(tool, version, {'paths': [rel], 'size_bytes': int(size_gb * GB)})
        if used:
            with open(store._marker(tool, version)) as fh:
                data = json.load(fh)
            data['last_used'] = used
            with open(store._marker(tool, version), 'w') as fh:
                json.dump(data, fh)
        return rel


class LayoutTest(_Base):
    def test_the_slug_is_the_image_and_the_mac_is_native(self):
        self.assertEqual(runtime_store.slug('node:22'), 'node_22')
        self.assertEqual(runtime_store.slug('ghcr.io/x/y:1.2'), 'ghcr_io_x_y_1_2')
        self.assertEqual(runtime_store.slug(''), runtime_store.NATIVE)

    def test_the_neutral_folder_is_empty_and_read_only(self):
        self.assertEqual(os.listdir(self.store.neutral), [])
        self.assertEqual(os.stat(self.store.neutral).st_mode & 0o777, 0o555)

    def test_no_marker_means_no_entry(self):
        os.makedirs(os.path.join(self.store.dir, 'mise', 'installs', 'node', '18.20.8'))
        self.assertIsNone(self.store.read('node', '18.20.8'))
        self.entry('node', '18.20.8')
        self.assertEqual(self.store.read('node', '18.20.8')['version'], '18.20.8')


class LockTest(_Base):
    def test_a_fill_holds_the_entry_exclusively(self):
        held = self.store.lock('node', '18.20.8', exclusive=True)
        try:
            self.assertIsNone(self.store.lock('node', '18.20.8', exclusive=True, block=False))
            self.assertIsNone(self.store.lock('node', '18.20.8', exclusive=False, block=False))
            other = self.store.lock('node', '20.1.0', exclusive=True, block=False)
            self.assertIsNotNone(other)
            os.close(other)
        finally:
            os.close(held)
        again = self.store.lock('node', '18.20.8', exclusive=True, block=False)
        self.assertIsNotNone(again)
        os.close(again)

    def test_runs_share_and_a_finished_fill_shares(self):
        fill = self.store.lock('node', '18.20.8', exclusive=True)
        Store.share(fill)
        run = self.store.lock('node', '18.20.8', exclusive=False, block=False)
        self.assertIsNotNone(run)
        self.assertIsNone(self.store.lock('node', '18.20.8', exclusive=True, block=False))
        os.close(fill)
        os.close(run)


class GcTest(_Base):
    def test_least_recently_used_goes_first(self):
        old = self.entry('node', '16.20.2', size_gb=0.5, used=1000)
        new = self.entry('node', '18.20.8', size_gb=0.4, used=2000)
        self.store.gc(200)  # 0.9 + 0.2 > 1 GB: the oldest must go
        self.assertIsNone(self.store.read('node', '16.20.2'))
        self.assertFalse(os.path.exists(os.path.join(self.store.dir, old)))
        self.assertIsNotNone(self.store.read('node', '18.20.8'))
        self.assertTrue(os.path.exists(os.path.join(self.store.dir, new)))

    def test_an_entry_a_run_holds_is_never_evicted(self):
        self.entry('node', '16.20.2', size_gb=0.5, used=1000)
        self.entry('node', '18.20.8', size_gb=0.4, used=2000)
        held = self.store.lock('node', '16.20.2', exclusive=False)
        try:
            self.store.gc(200)
        finally:
            os.close(held)
        self.assertIsNotNone(self.store.read('node', '16.20.2'))
        self.assertIsNone(self.store.read('node', '18.20.8'))

    def test_everything_in_use_is_a_named_stop(self):
        self.entry('node', '16.20.2', size_gb=0.6, used=1000)
        held = self.store.lock('node', '16.20.2', exclusive=False)
        try:
            with self.assertRaises(RuntimeStop) as got:
                self.store.gc(600)
        finally:
            os.close(held)
        self.assertIn('The runtime store is full', got.exception.sentence)
        self.assertIn('VARIC_RUNTIME_STORE_MAX_GB', got.exception.sentence)

    def test_other_images_count_against_one_cap(self):
        self.entry('node', '16.20.2', size_gb=0.7, used=1000, slug='python_3_12')
        self.assertEqual(self.store.used_bytes(), int(0.7 * GB))
        self.store.gc(400)
        self.assertEqual(self.store.used_bytes(), 0)

    def test_a_short_disk_is_a_named_stop(self):
        free = mock.Mock(free=GB // 10)
        with mock.patch.object(runtime_store.shutil, 'disk_usage', return_value=free):
            with self.assertRaises(RuntimeStop) as got:
                self.store.gc(100)
        self.assertIn('GB free', got.exception.sentence)

    def test_dead_fills_and_unmarked_installs_go_once_stale(self):
        stale = os.path.join(self.store.dir, 'mise', 'installs', 'python', '3.9.21')
        young = os.path.join(self.store.dir, 'mise', 'installs', 'python', '3.9.25')
        build = self.store.build_dir()
        for d in (stale, young):
            os.makedirs(d)
        kept = self.entry('node', '18.20.8')
        long_ago = time.time() - runtime_store.STALE_S - 60
        for d in (stale, build, os.path.join(self.store.dir, kept)):
            os.utime(d, (long_ago, long_ago))
        self.store.gc()
        self.assertFalse(os.path.exists(stale))
        self.assertFalse(os.path.exists(build))
        self.assertTrue(os.path.exists(young))
        self.assertTrue(os.path.exists(os.path.join(self.store.dir, kept)))


class WipeTest(unittest.TestCase):
    """A Ruby that built without `socket` (e2e 05-ruby) left aliases, a backend file, shims."""

    def test_a_failed_fill_leaves_no_alias_backend_file_or_shim(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ruby = os.path.join(d, 'mise', 'installs', 'ruby')
        os.makedirs(os.path.join(ruby, '3.1.4', 'bin'))
        for b in ('ruby', 'gem', 'bundle'):
            open(os.path.join(ruby, '3.1.4', 'bin', b), 'w').close()
        os.symlink('3.1.4', os.path.join(ruby, '3.1'))
        os.symlink('3.1.4', os.path.join(ruby, '3'))
        open(os.path.join(ruby, '.mise.backend.toml'), 'w').close()
        shims = os.path.join(d, 'mise', 'shims')
        os.makedirs(shims)
        for b in ('ruby', 'gem', 'bundle', 'node'):
            os.symlink('/nonexistent/mise', os.path.join(shims, b))
        runtime_store.wipe(d, 'ruby', '3.1.4')
        self.assertFalse(os.path.lexists(ruby))
        self.assertEqual(os.listdir(shims), ['node'])

    def test_another_version_keeps_its_folder_and_shims(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ruby = os.path.join(d, 'mise', 'installs', 'ruby')
        for v in ('3.1.4', '3.2.2'):
            os.makedirs(os.path.join(ruby, v, 'bin'))
        os.symlink('3.1.4', os.path.join(ruby, '3.1'))
        os.symlink('3.2.2', os.path.join(ruby, '3.2'))
        os.makedirs(os.path.join(d, 'mise', 'shims'))
        os.symlink('/x', os.path.join(d, 'mise', 'shims', 'ruby'))
        runtime_store.wipe(d, 'ruby', '3.1.4')
        self.assertEqual(sorted(os.listdir(ruby)), ['3.2', '3.2.2'])
        self.assertTrue(os.path.lexists(os.path.join(d, 'mise', 'shims', 'ruby')))


if __name__ == '__main__':
    unittest.main()
