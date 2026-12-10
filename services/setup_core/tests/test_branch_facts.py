"""The branch setup runs on, and the stale-branch disclosure (R744).

python3 -m unittest setup_core.tests.test_branch_facts -v
"""

import calendar
import unittest

from setup_core import branch_facts as bf

DAY = 86400
NOW = calendar.timegm((2026, 12, 9, 12, 0, 0))
OLD = calendar.timegm((2025, 1, 27, 9, 0, 0))
SHA = 'abc1234def5678'


def branch(**kw) -> dict:
    return {'name': 'main', 'commit': SHA, 'date': OLD, 'default': 'master',
            'default_commit': 'f' * 40, 'default_date': NOW - 3600, **kw}  # fmt: skip


class StaleTest(unittest.TestCase):
    def test_the_incident_is_stale(self):
        self.assertTrue(bf.stale(branch()))

    def test_the_default_branch_itself_is_never_stale(self):
        self.assertFalse(bf.stale(branch(name='master')))

    def test_a_default_that_is_neither_main_nor_master(self):
        self.assertTrue(bf.stale(branch(name='main', default='trunk')))
        self.assertFalse(bf.stale(branch(name='develop', default='develop')))

    def test_within_the_threshold_is_not_stale(self):
        recent = NOW - (bf.STALE_DAYS - 1) * DAY
        self.assertFalse(bf.stale(branch(date=recent)))
        self.assertTrue(bf.stale(branch(date=NOW - 3600 - (bf.STALE_DAYS + 1) * DAY)))

    def test_unknown_default_or_dates_say_nothing(self):
        self.assertFalse(bf.stale(branch(default='')))
        self.assertFalse(bf.stale(branch(default_date=0)))
        self.assertFalse(bf.stale({}))
        self.assertFalse(bf.stale(None))
        self.assertFalse(bf.stale(branch(default='bad name; rm')))


class WordsTest(unittest.TestCase):
    def test_first_status_line(self):
        self.assertEqual(
            bf.line(branch(), NOW),
            "Setting up `main` @abc1234 (last change 2025-01-27). The repository's default "
            'branch is `master` (changed today).',
        )
        self.assertEqual(bf.line(branch(name='master'), NOW), '')

    def test_an_older_default_head_is_dated(self):
        said = bf.line(branch(default_date=NOW - 40 * DAY), NOW)
        self.assertIn('(last change 2026-10-30)', said)

    def test_facts_block(self):
        block = bf.facts_block(branch(), NOW)
        self.assertTrue(block.startswith('## Branch\nSetting up `main` @abc1234'))
        self.assertIn('days behind the default branch', block)
        fine = bf.facts_block(branch(name='master', date=NOW - DAY), NOW)
        self.assertEqual(
            fine, '## Branch\nSetup runs on branch `master` @abc1234 (last change 2026-12-08).'
        )
        self.assertEqual(bf.facts_block({}), '')

    def test_difference_reads_as_a_clause(self):
        self.assertTrue(bf.difference(branch(), NOW).startswith('setting up `main`'))
        self.assertEqual(bf.difference(branch(name='master'), NOW), '')


if __name__ == '__main__':
    unittest.main()
