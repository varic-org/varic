"""The writer refuses; it never scrubs.

Most of this module tested the v1 recipe file -- write it, read it back, forget it -- which was
deleted on 2026-09-20 with the v1 planner. What a person keeps now is the runbook and plan under
`.varic/`, and the route tests cover that end of it.

The REFUSAL is what survived, because it was never about the file format. A recorded setup that
carries a secret VALUE is a bug upstream in the shell or the agent, and quietly removing the
evidence would hide that while writing a record which no longer matches what ran.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_store -v
"""

from __future__ import annotations

import unittest

from setup_core import store


def _cmd(**kw):
    base = {'argv': ['npm', 'ci'], 'verdict': 'run', 'exit_code': 0}
    base.update(kw)
    return base


class RefusalTest(unittest.TestCase):
    def test_a_secret_in_an_argument_is_named(self):
        found = store.offending_commands([_cmd(argv=['psql', 'postgres://u:hunter2@db/app'])])
        self.assertTrue(found)
        self.assertIn('secret value', found[0])

    def test_the_offending_command_is_quoted_so_a_person_can_find_it(self):
        # "something carried a secret" is not actionable. The argv is what makes it fixable.
        found = store.offending_commands([_cmd(argv=['psql', 'postgres://u:hunter2@db/app'])])
        self.assertIn('psql', found[0])

    def test_a_secret_fed_in_on_stdin_is_caught_too(self):
        found = store.offending_commands(
            [_cmd(argv=['sh'], stdin='API_KEY=sk-abcdefghijklmnopqrst')]
        )
        self.assertTrue(found)
        self.assertIn('feeds in', found[0])

    def test_a_secret_quoted_in_the_runbook_prose_is_caught(self):
        # The agent writes the runbook and it quotes what it ran, so the prose is a second
        # way for the same value to reach disk.
        found = store.offending_commands([], runbook='Run `psql postgres://u:hunter2@db/app`\n')
        self.assertTrue(found)
        self.assertIn('runbook', found[0])

    def test_an_ordinary_setup_is_not_accused(self):
        # A guard that fires on `npm ci` gets switched off, and then it guards nothing.
        clean = [
            _cmd(),
            _cmd(argv=['npm', 'run', 'dev']),
            _cmd(argv=['docker', 'compose', 'up', '-d']),
            _cmd(argv=['curl', 'http://localhost:3000/']),
        ]
        self.assertEqual(
            store.offending_commands(clean, runbook='# How to run\n\n1. `npm ci`\n'), []
        )

    def test_a_password_already_masked_is_not_a_secret(self):
        # The live mask keeps a connection string and hides only its password: the runbook
        # quoting it is the setup a teammate needs, not a leak.
        runbook = 'Set `DATABASE_URL=postgres://app:••••@localhost:5432/app` in .env'
        self.assertEqual(store.offending_commands([], runbook), [])

    def test_a_malformed_entry_is_skipped_rather_than_crashing_the_write(self):
        self.assertEqual(store.offending_commands([None, 'nonsense', 42, _cmd()]), [])

    def test_nothing_recorded_is_nothing_to_refuse(self):
        self.assertEqual(store.offending_commands(None), [])
        self.assertEqual(store.offending_commands([], ''), [])


class UncommittedNoteTest(unittest.TestCase):
    def test_the_user_is_told_the_write_is_uncommitted(self):
        # Setup deliberately inverts R53 (preview never writes to your repo). A write the
        # person did not hear about is the part that would make that inversion a problem.
        note = store.is_uncommitted_change('/anywhere')
        self.assertFalse(note['committed'])
        self.assertIn('uncommitted', note['note'])

    def test_it_runs_no_git(self):
        # R376: setup_core runs no VCS commands at all. It reports the fact and lets the
        # surface phrase it, so this answers for a path that does not exist.
        self.assertFalse(store.is_uncommitted_change('/nope/not/a/repo')['committed'])


if __name__ == '__main__':
    unittest.main()
