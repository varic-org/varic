"""The base every `test_e2e_desktop_*.py` journey stands on: one desktop-profile stack per
test (`_desktop_stack.py`), the real runner started as the app starts it, and what a red
journey needs to be read -- the runner's output and the tail of the server's log.

Declares no tests, and is not named `test_*`, so nothing discovers it as a module.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

import _desktop_stack as stack  # noqa: E402

BUDGET_S = int(os.environ.get('E2E_BUDGET_S') or 120)


class DesktopJourney(unittest.TestCase):
    def setUp(self):
        self.S = stack.boot(name='journey')
        self.addCleanup(stack.shutdown, self.S)
        self.web = stack.session(self.S)
        self.pid = self.S['pid']
        self.runner = None
        self.runner_out = ''
        self.addCleanup(self.stop_runner)
        self.main0 = self.git('rev-parse', 'main')

    # -- the stack ----------------------------------------------------------------------
    def git(self, *args, check=True):
        return stack.git(self.S, *args, check=check)

    def api(self, method, path, body=None):
        """(status, body) for a devtools route of this project."""
        sep = '&' if '?' in path else '?'
        return self.web.try_call(method, f'/api/devtools{path}{sep}project_id={self.pid}', body)

    def ok(self, method, path, body=None):
        status, out = self.api(method, path, body)
        self.assertEqual(status, 200, f'{method} {path} -> {status}: {out}')
        return out

    def start_runner(self):
        self.runner = stack.start_runner(self.S)
        return self.runner

    def stop_runner(self):
        if self.runner is not None:
            self.runner_out += stack.stop_runner(self.runner)
            self.runner = None
        return self.runner_out

    def evidence(self):
        """What a failed assertion appends: the runner's words and the server's last lines."""
        return (
            f'\n--- runner ---\n{self.runner_out[-4000:]}'
            f'\n--- server log (tail) ---\n{stack.server_log(self.S)[-3000:]}'
        )

    def branches(self, *patterns):
        out = self.git('branch', '--list', '--format=%(refname:short)', *patterns)
        return [b for b in out.splitlines() if b.strip()]
