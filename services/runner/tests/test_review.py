import unittest

from runner.main import (
    _load_persona,
    _parse_review_issues,
)


class TestLoadPersona(unittest.TestCase):
    def test_loads_bughunter_body_without_frontmatter(self):
        body = _load_persona('bughunter')
        self.assertIsNotNone(body)
        self.assertTrue(body)
        self.assertFalse(body.startswith('---'))
        self.assertNotIn('name: bughunter', body)
        self.assertIn('Bughunter', body)

    def test_missing_persona_returns_none(self):
        self.assertIsNone(_load_persona('nonexistent'))


class TestParseReviewIssues(unittest.TestCase):
    def test_parses_issue_lines(self):
        text = 'preamble\n<<<ISSUES>>>\nbug one\nbug two\n<<<END>>>\ntrailer'
        self.assertEqual(_parse_review_issues(text), ['bug one', 'bug two'])

    def test_none_returns_empty(self):
        text = '<<<ISSUES>>>\nNONE\n<<<END>>>'
        self.assertEqual(_parse_review_issues(text), [])

    def test_no_block_returns_empty(self):
        self.assertEqual(_parse_review_issues('no markers here'), [])

    def test_blank_lines_and_none_lines_dropped(self):
        text = '<<<ISSUES>>>\n\nreal bug\nNONE\n\n<<<END>>>'
        self.assertEqual(_parse_review_issues(text), ['real bug'])

    def test_preserves_case(self):
        text = '<<<ISSUES>>>\nNull deref in Foo.Bar\n<<<END>>>'
        self.assertEqual(_parse_review_issues(text), ['Null deref in Foo.Bar'])


if __name__ == '__main__':
    unittest.main()
