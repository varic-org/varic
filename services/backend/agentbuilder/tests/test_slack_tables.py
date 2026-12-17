"""Markdown tables in Slack: Slack draws no tables, so a small one is posted as an aligned
monospace block, and any one becomes CSV for a file. Code inside a fence is never touched.

Hermetic: pure functions.

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_slack_tables
"""

from django.test import SimpleTestCase

from ..slack import to_mrkdwn
from ..slack_tables import find, render, to_csv

TABLE = '| Day | **PRs** |\n|---|--:|\n| `Mon` | 3 |\n| [Tue](https://x) | 12 |'


class RenderTests(SimpleTestCase):
    def test_a_table_is_an_aligned_block_with_inline_markdown_stripped(self):
        self.assertEqual(
            render(f'Counts:\n{TABLE}\nDone.'),
            'Counts:\n```\nDay  PRs\n---  ---\nMon    3\nTue   12\n```\nDone.',
        )

    def test_a_table_inside_a_fence_is_left_alone(self):
        text = f'```\n{TABLE}\n```'
        self.assertEqual(render(text), text)

    def test_text_with_pipes_but_no_separator_row_is_not_a_table(self):
        text = 'a | b\nc | d'
        self.assertEqual(render(text), text)

    def test_to_mrkdwn_posts_the_block_escaped_and_untouched_by_bold(self):
        out = to_mrkdwn('| a<b | **x** |\n|---|---|\n| 1 | 2 |')
        self.assertEqual(out, '```\na&lt;b  x\n---  -\n  1  2\n```')

    def test_a_prose_line_with_a_pipe_over_a_rule_is_not_a_table(self):
        text = 'Run `ls | grep x` first.\n---\nThen this.'
        self.assertEqual(render(text), text)

    def test_wide_characters_count_two_columns(self):
        out = render('| n | v |\n|---|---|\n| 日本 | 1 |\n| ab | 22 |')
        self.assertEqual(out, '```\nn      v\n----  --\n日本   1\nab    22\n```')


class CsvTests(SimpleTestCase):
    def test_find_returns_each_table_outside_fences_with_its_rows(self):
        lines = f'x\n{TABLE}\n\n```\n{TABLE}\n```'.split('\n')
        [(start, end, rows)] = find(lines)
        self.assertEqual((start, end), (1, 5))
        self.assertEqual(rows, [['Day', 'PRs'], ['Mon', '3'], ['Tue', '12']])

    def test_rows_become_csv_with_quoting(self):
        self.assertEqual(to_csv([['a', 'b'], ['x, y', '1']]), 'a,b\n"x, y",1\n')
