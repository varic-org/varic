"""Journey R0 on the desktop app's backend: project -> ticket -> done, nothing pushed.

The backend's desktop profile started as the app starts it, a LOCAL project created from a
folder, the REAL runner with the environment the shell gives it, the stub `claude`. One
ticket outside any workstream is run to `done`, and what is left is a branch in the folder:
the default branch has not moved, the folder's checkout has not changed, there is no remote.

`infra/scripts/e2e_desktop_backend.py` walks the same run inside a longer script (rulebook
scan, chat, setup, quit). This is the one journey as a test with a name, so a requirement
can link to it.

    python -m unittest infra.scripts.journeys.test_e2e_desktop_classic -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # siblings, by bare name

from _journey_case import BUDGET_S, TICKET, DesktopJourney  # noqa: E402


class TestE2EDesktopClassic(DesktopJourney):
    def test_full_local_run_leaves_branch_pushes_nothing(self):
        before = (self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain'))

        ticket = self.ok('POST', '/tickets/', {'type': 'feature', **TICKET})
        self.assertEqual(ticket['status'], 'ready', ticket)
        terminal = self.run_to_terminal(ticket['id'])
        row = self.ticket_status(ticket['id'])
        self.stop_runner()
        self.assertEqual(
            terminal,
            'done',
            f'the ticket did not reach done within {BUDGET_S}s: {row.get("status")!r} '
            f'note={row.get("last_run_note")!r}{self.evidence()}',
        )

        # What is left: ONE branch beside the default one, holding the worker's commit, and
        # nothing else moved. Its name is the ticket's own (R24, `feat|fix/<slug>-j<job>`):
        # the app starts the runner in base-branch mode, and a ticket outside any workstream
        # on this computer is claimed with no base branch.
        job = [b for b in self.branches() if b != 'main']
        self.assertEqual(len(job), 1, f'expected one job branch, got {job}{self.evidence()}')
        self.assertRegex(job[0], r'^(feat|fix)/add-a-subtract-function-to-calc-j\d+$')
        self.assertIn('stub worker commit', self.git('log', '--oneline', job[0]))
        self.assertEqual(
            self.git('rev-parse', 'main'), self.main0, 'the default branch moved on a classic run'
        )
        self.assertEqual(
            (self.git('rev-parse', 'HEAD'), self.git('status', '--porcelain')),
            before,
            'the folder itself changed: the run must work beside it, not in it',
        )
        self.assertEqual(self.git('remote'), '', 'a remote appeared: something was set up to push')
        self.assertIn('Operating in local repo', self.runner_out, self.evidence())


if __name__ == '__main__':
    unittest.main()
