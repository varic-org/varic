"""The cage's argv mounts the workspace where the project's compose file puts its code.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_cage_layout -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from setup_core.tests.test_compose_app import DJANGO
from setup_engine import container
from setup_engine.tests.test_cage import _cage, _enabled


def _volumes(argv):
    return [argv[i + 1] for i, tok in enumerate(argv[:-1]) if tok == '--volume']


class LayoutArgvTest(unittest.TestCase):
    def test_a_layout_folder_is_the_workspace_mounted_again(self):
        rt = container.Runtime(bin='docker')
        argv = container.run_argv(
            rt, image='i', name='n', workspace='/w/1', layout=(('.', '/app'), ('fe', '/app/fe'))
        )
        self.assertEqual(
            _volumes(argv), ['/w/1:/work/app:rw', '/w/1:/app:rw', '/w/1/fe:/app/fe:rw']
        )

    def test_a_folder_outside_the_workspace_is_never_mounted(self):
        rt = container.Runtime(bin='docker')
        argv = container.run_argv(
            rt, image='i', name='n', workspace='/w/1', layout=(('..', '/app'),)
        )
        self.assertEqual(_volumes(argv), ['/w/1:/work/app:rw'])


class CageReadsComposeTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_a_compose_project_is_also_at_its_own_path(self):
        with open(os.path.join(self.root, 'docker-compose.yml'), 'w') as fh:
            fh.write(DJANGO)
        with _enabled():
            argv = _cage(self.root).create_argv()
        self.assertIn(f'{self.root}:/app:rw', _volumes(argv))

    def test_a_project_without_compose_gets_only_the_workspace(self):
        with _enabled():
            argv = _cage(self.root).create_argv()
        self.assertEqual(
            [v for v in _volumes(argv) if v.endswith(':rw')], [f'{self.root}:/work/app:rw']
        )


if __name__ == '__main__':
    unittest.main()
