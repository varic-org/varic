"""The runner installs `proc_core.proctree` before it serves anything.

Run: PYTHONPATH=services python -m unittest runner.tests.test_proctree_install -v
"""

from __future__ import annotations

import sys
import unittest
from unittest import mock


class TheRunnerInstallsItTest(unittest.TestCase):
    def test_the_cli_installs_the_handler_before_it_serves_anything(self):
        from proc_core import proctree
        from runner import main

        with (
            mock.patch.object(proctree, 'install') as install,
            mock.patch.object(sys, 'argv', ['varic-runner']),
            mock.patch('builtins.print'),
            mock.patch('argparse.ArgumentParser.print_help'),
            self.assertRaises(SystemExit),
        ):
            main.cli()
        install.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
