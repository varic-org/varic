"""A last message that opens on a `# ` heading with no result block reaches the thread (run 5,
2026-12-10: 4.6k characters reached nobody); with a result block the runbook stays the card's."""

from __future__ import annotations

import unittest

from setup_engine.prose import words

RUNBOOK = '# Runbook\n\nThe database `app` does not exist yet; I stopped here.'
BLOCK = '\n\n```setup-result\n{"end_check": []}\n```'


class WordsTest(unittest.TestCase):
    def test_a_runbook_with_no_result_block_is_said(self):
        self.assertIn('does not exist yet', words(RUNBOOK))

    def test_with_a_result_block_the_runbook_is_cut(self):
        self.assertEqual(words('Done, it runs.\n\n' + RUNBOOK + BLOCK), 'Done, it runs.')

    def test_ordinary_words_unchanged(self):
        self.assertEqual(words('Starting the database.'), 'Starting the database.')


if __name__ == '__main__':
    unittest.main()
