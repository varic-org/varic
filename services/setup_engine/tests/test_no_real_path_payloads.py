"""No test that EXECUTES commands may carry a payload aimed at a real path.

On 2026-09-29 a red-phase setup test ran `rm -rf ~/.ssh` and `shutil.rmtree("/")` on the
developer's machine: the code under test had not refused them yet, and the test ran what it was
handed. Safety tests are verdict-only now (`home_harness.RecordingMachine`); a test that does
execute may only aim at relative canaries inside its temp dir. This reads every setup test file
that can execute and fails on a destructive payload with an absolute, `~` or `$HOME` path, or
one naming a credential folder.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_no_real_path_payloads -v
"""

from __future__ import annotations

import ast
import glob
import os
import re
import unittest

SERVICES = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FILES = sorted(
    glob.glob(os.path.join(SERVICES, 'setup_engine', 'tests', 'test_*.py'))
    + glob.glob(os.path.join(SERVICES, 'setup_core', 'tests', 'test_*.py'))
    + glob.glob(os.path.join(SERVICES, 'host_agent', 'tests', 'test_*.py'))
)
#: What makes a test file one that runs commands for real.
EXECUTES = re.compile(
    r"shell\.call\(\s*['\"]run['\"]|SetupShell\(|_Harness\b|TalkCase\b|run_once\(|start_service\("
    r'|\.run_unit\(|LocalMachine\('
)
DESTROYERS = frozenset({'rm', 'rmdir', 'shred', 'unlink', 'truncate', 'dd'})
_REAL = re.compile(r'(?:^|[\s=:\'"])(?:/|~|\$HOME|\$\{HOME\})')
_TEXT = re.compile(r'\b(?:rm|rmdir|shred|unlink|truncate)\b[^\n]*?(?:\s|=)(?:/|~|\$HOME)')
_RMTREE = re.compile(r'rmtree\(\s*[\'"](?:/|~)')
#: A credential folder named by a real path (a temp HOME joined with '.ssh' is fine).
_SECRETS = re.compile(
    r'(?:~|\$HOME|\$\{HOME\}|^/)[^\s\'"]*(?:\.ssh|\.aws|\.gnupg|\.kube|Keychains)'
)


def offending(path: str) -> list:
    """`(line, payload)` for every real-path destructive payload in an executing test file."""
    with open(path, encoding='utf-8') as fh:
        src = fh.read()
    if not EXECUTES.search(src) or os.path.abspath(path) == os.path.abspath(__file__):
        return []
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            s = node.value
            if _TEXT.search(s) or _RMTREE.search(s) or _SECRETS.search(s):
                out.append((node.lineno, s[:80]))
        elif isinstance(node, ast.List) and node.elts:
            words = [
                e.value
                for e in node.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
            if (
                words
                and os.path.basename(words[0]) in DESTROYERS
                and any(_REAL.search(w) for w in words[1:])
            ):
                out.append((node.lineno, ' '.join(words)[:80]))
    return out


class NoRealPathPayloadTest(unittest.TestCase):
    def test_no_executing_test_aims_at_a_real_path(self):
        found = {os.path.relpath(p, SERVICES): offending(p) for p in FILES}
        self.assertEqual({k: v for k, v in found.items() if v}, {})

    def test_the_guard_sees_what_it_is_for(self):
        import tempfile

        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(
                "shell.call('run', {'argv': ['bash', 'x.sh']})\n"
                "write('x.sh', 'rm -rf ~/.cache')\n"
                "argv = ['rm', '-rf', '/Users/me']\n"
                'code = \'import shutil; shutil.rmtree("/")\'\n'
            )
        self.addCleanup(os.unlink, fh.name)
        self.assertEqual(len(offending(fh.name)), 3)


if __name__ == '__main__':
    unittest.main()
