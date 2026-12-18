"""R866: every web frontend the repository declares must be loaded by Varic's end check."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

from setup_engine import frontends
from setup_engine.tests.test_conversation import _Harness

NEXT = {
    'dev': 'npm run build:workspaces && next dev ./frontend -p 3000',
    'storybook': 'storybook dev -p 6006',
}


def _pkg(root, rel, scripts):
    os.makedirs(os.path.join(root, rel), exist_ok=True)
    with open(os.path.join(root, rel, 'package.json'), 'w') as fh:
        json.dump({'scripts': scripts}, fh)


class FindTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_the_dev_servers_are_found_and_nothing_else(self):
        _pkg(self.root, '.', NEXT)
        _pkg(self.root, 'web', {'dev': 'vite --host'})
        _pkg(self.root, 'frontend/packages/icons', {'start': 'webpack serve --port 3000'})
        _pkg(self.root, 'frontend/packages/kit', {'storybook': 'storybook dev -p 6006'})
        _pkg(self.root, 'lib', {'dev': 'vite build --watch'})
        _pkg(self.root, 'docs', {'dev': 'vite'})
        _pkg(self.root, 'node_modules/x', {'dev': 'next dev'})
        found = {(f['dir'], f['port']) for f in frontends.find(self.root)}
        self.assertEqual(found, {('.', 3000), ('web', 5173)})

    def test_the_end_check_must_load_each_one(self):
        _pkg(self.root, '.', NEXT)
        backend = [{'kind': 'login_ok', 'app_url': 'http://localhost:8000/admin/'}]
        [said] = frontends.unchecked(self.root, backend)
        self.assertIn('port 3000', said)
        both = [*backend, {'kind': 'http_ok', 'url': 'http://localhost:3000/'}]
        self.assertEqual(frontends.unchecked(self.root, both), [])

    def test_a_repo_with_no_frontend_asks_for_nothing(self):
        _pkg(self.root, '.', {'test': 'vitest run'})
        self.assertEqual(frontends.find(self.root), [])
        self.assertEqual(frontends.facts(self.root), '')


class VerdictTest(_Harness, unittest.TestCase):
    def test_a_backend_only_end_check_is_not_verified(self):
        _pkg(self.repo, '.', NEXT)

        def script(s, prompt):
            s.shell.call('write_file', {'path': 'ready.txt', 'content': 'x'})
            return (
                '# How to run\n\nsteps\n\n```setup-result\n'
                '{"end_check": [{"kind": "file_exists", "path": "ready.txt"}]}\n```'
            )

        conv = self._conv(script, idle_s=0.1)
        conv.run('')
        self.assertFalse(conv.outcome['verified'])
        self.assertIn('npm run dev', ' '.join(conv.outcome.get('problems') or []))
        self.assertIn('port 3000', self.sessions[0].prompts[0])


if __name__ == '__main__':
    unittest.main()
