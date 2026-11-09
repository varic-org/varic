"""The `varic-review` block a Review turn ends with, as the server reads it.

    cd services && python3 -m unittest plans_core.tests.test_review_fence -v

Its client twin is `decodeReviewFence` (`apps/frontend/.../ChatTab/helpers.ts`). The cases
are the old orchestrator's, shape for shape: anything that is not exactly one terminal
block with a real count is prose, and the reason is named.
"""

import unittest

from plans_core.review import REVIEW_TAG, parse_review_fence


def _review(body, tail=''):
    return f'## Findings\n1. [bug] a.py\n\n```{REVIEW_TAG}\n{body}\n```{tail}'


class ReviewFenceTest(unittest.TestCase):
    def test_a_terminal_block_with_a_count_is_a_review(self):
        meta, reason = parse_review_fence(
            _review('{"findings": 2, "files_reviewed": [" a.py ", ""]}')
        )
        self.assertEqual((meta, reason), ({'findings': 2, 'files_reviewed': ['a.py']}, ''))

    def test_finding_nothing_is_still_a_review(self):
        meta, _ = parse_review_fence(_review('{"findings": 0}'))
        self.assertEqual(meta, {'findings': 0, 'files_reviewed': []})

    def test_what_is_not_one_terminal_block_is_prose_and_says_why(self):
        block = '{"findings": 1, "files_reviewed": ["a.py"]}'
        cases = {
            'absent': '## Findings\nNone.',
            'bad_json': _review('{"findings": 1,'),
            'not_terminal': _review(block, tail='\n\n```python\nprint(1)\n```'),
            'multiple_fences': _review(block) + '\n\n' + _review(block),
            'unclosed_fence': f'x\n\n```{REVIEW_TAG}\n{block}',
        }
        for reason, text in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(parse_review_fence(text), (None, reason))

    def test_a_count_that_is_not_a_count_is_refused(self):
        for bad in ('true', '-1', '"3"', '1.5', 'null'):
            with self.subTest(findings=bad):
                self.assertEqual(
                    parse_review_fence(_review(f'{{"findings": {bad}}}')), (None, 'bad_findings')
                )

    def test_a_count_no_review_could_have_is_refused(self):
        self.assertEqual(parse_review_fence(_review('{"findings": 10000}'))[1], '')
        self.assertEqual(parse_review_fence(_review('{"findings": 10001}')), (None, 'bad_findings'))

    def test_only_a_newline_ends_a_line_as_the_client_reads_it(self):
        # U+2028 inside a path is one line to the client's /\r?\n/; it must be one here.
        meta, reason = parse_review_fence(
            _review('{"findings": 1, "files_reviewed": ["a\u2028b.py"]}')
        )
        self.assertEqual((meta, reason), ({'findings': 1, 'files_reviewed': ['a\u2028b.py']}, ''))
        windows = _review('{"findings": 1}').replace('\n', '\r\n')
        self.assertEqual(parse_review_fence(windows)[0], {'findings': 1, 'files_reviewed': []})
        # A form feed is not a line break either: this is ONE line, so it opens no block.
        self.assertEqual(
            parse_review_fence('prose\x0c```varic-review\n{"findings": 1}\n```'), (None, 'absent')
        )

    def test_files_that_are_not_a_list_are_refused(self):
        self.assertEqual(
            parse_review_fence(_review('{"findings": 1, "files_reviewed": "a.py"}')),
            (None, 'bad_files_reviewed'),
        )


if __name__ == '__main__':
    unittest.main()
