"""The hosted MongoDB server's tarball is the same bytes wherever it is packed.

MONGODB_MCP_SHA256 is taken on one machine and checked on another (desktop-release.yml, then
release.sh, then the app), so nothing of the packing machine may reach the file: not times,
owners, umask, file order, npm's shims or its hidden lockfile. No npm here: a fake tree.

    python3 -m unittest discover -s infra/scripts/tests -p test_pack_hosted_mongodb.py -v
"""

import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pack_hosted_mongodb as pack  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def _tree(root, mtime, umask_mode):
    files = {
        'package.json': '{}',
        'package-lock.json': '{}',
        'node_modules/mongodb-mcp-server/dist/index.js': 'import "./esm/index.js";',
        'node_modules/mongodb-mcp-server/dist/esm/index.js': '#!/usr/bin/env node\n',
        'node_modules/bson/lib/bson.cjs': 'module.exports = {};',
        'node_modules/.package-lock.json': f'{{"t": {mtime}}}',
        'node_modules/.bin/mongodb-mcp-server': 'shim',
    }
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
        p.chmod(umask_mode)
    (root / 'node_modules/mongodb-mcp-server/dist/esm/index.js').chmod(0o775)
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            os.utime(Path(dirpath) / name, (mtime, mtime))


class PackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def _pack(self, name, mtime, mode):
        root = self.tmp / name
        _tree(root, mtime, mode)
        out = self.tmp / f'{name}.tgz'
        return pack.pack(root, out), out

    def test_same_tree_same_bytes_whatever_the_machine_left_on_it(self):
        sha_a, a = self._pack('a', 1_000_000, 0o644)
        sha_b, b = self._pack('b', 2_000_000, 0o664)
        self.assertEqual(sha_a, sha_b)
        self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_the_tree_the_app_extracts(self):
        _, out = self._pack('a', 1_000_000, 0o600)
        with tarfile.open(out) as tar:
            members = {m.name: m for m in tar.getmembers()}
        self.assertIn('node_modules/mongodb-mcp-server/dist/index.js', members)
        self.assertNotIn('node_modules/.bin', members)
        self.assertNotIn('node_modules/.package-lock.json', members)
        self.assertEqual(list(members), sorted(members))
        for m in members.values():
            self.assertEqual((m.mtime, m.uid, m.gid, m.uname, m.gname), (0, 0, 0, '', ''), m.name)
            self.assertIn(m.mode, (0o644, 0o755), m.name)
        self.assertEqual(members['node_modules/mongodb-mcp-server/dist/esm/index.js'].mode, 0o755)
        self.assertEqual(members['node_modules/bson/lib/bson.cjs'].mode, 0o644)

    def test_a_symlink_is_refused(self):
        root = self.tmp / 'a'
        _tree(root, 1_000_000, 0o644)
        (root / 'node_modules/link').symlink_to('bson')
        with self.assertRaises(SystemExit):
            pack.pack(root, self.tmp / 'a.tgz')

    def test_the_app_asks_the_feed_for_the_name_it_packs(self):
        self.assertEqual(pack.tarball_name('3.5.0'), 'mongodb-mcp-server-3.5.0.tgz')
        hosted = (ROOT / 'apps/desktop/lib/hosted.js').read_text()
        self.assertIn('/hosted/mongodb-mcp-server-${pin.version}.tgz', hosted)


if __name__ == '__main__':
    unittest.main()
