"""`oomcheck`: a build the kernel killed, told apart from a build that failed.

Run: python3 -m unittest runner.tests.test_oomcheck -v
"""

import unittest
from subprocess import CompletedProcess
from unittest import mock

from runner import oomcheck


def _run(rc, out=''):
    done = CompletedProcess(['npm', 'run', 'build'], rc, '', out)
    with mock.patch.object(oomcheck.subprocess, 'run', return_value=done):
        return oomcheck.run(['npm', 'run', 'build'])[1]


class KilledTest(unittest.TestCase):
    def test_only_a_sigkill_exit_is_memory(self):
        self.assertTrue(_run(137, 'Killed'))
        self.assertTrue(_run(-9))
        self.assertFalse(_run(0, 'Killed'))
        self.assertFalse(_run(1, 'sh: line 1:  4242 Killed   vite build'))
        self.assertFalse(_run(1, 'npm error signal SIGKILL'))
        self.assertFalse(
            _run(134, 'FATAL ERROR: Reached heap limit - JavaScript heap out of memory')
        )
        self.assertFalse(_run(-15))


class EveryGateSpawnGoesThroughItTest(unittest.TestCase):
    """The runner survives a child's OOM kill now, so every check it runs must be able to
    tell one: a gate that spawns with plain `subprocess.run` turns a kill into a fail."""

    def test_gates_never_calls_subprocess_run_itself(self):
        import ast
        import inspect

        from runner import gates

        tree = ast.parse(inspect.getsource(gates))
        direct = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and node.attr in ('run', 'Popen', 'call', 'check_call', 'check_output')
            and isinstance(node.value, ast.Name)
            and node.value.id == 'subprocess'
        ]
        self.assertEqual(direct, [], 'gates.py spawns past oomcheck.run')


if __name__ == '__main__':
    unittest.main()
