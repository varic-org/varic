"""`_pr_naming`'s `issue_lines` seam: the workstream's issue links on the claim become lines in
the pull request body ("Implements UF-1394"). Absent or malformed, the body is unchanged.

    PYTHONPATH=services python -m unittest runner.tests.test_pr_issue_lines -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.main import _pr_naming

URL = 'https://acme.atlassian.net/browse/UF-1394'


def body(issue_lines):
    return _pr_naming(['T-1'], ['Fix login'], 'fix/UF-1394-login', issue_lines=issue_lines)[1]


class PrIssueLinesTests(unittest.TestCase):
    def test_an_implementing_issue_with_a_url_is_a_link(self):
        out = body([{'key': 'UF-1394', 'url': URL, 'role': 'implements'}])
        self.assertTrue(out.endswith(f'Branch: `fix/UF-1394-login`\n\nImplements [UF-1394]({URL})'))

    def test_a_key_with_no_url_is_plain_text(self):
        self.assertTrue(
            body([{'key': 'UF-1394', 'url': '', 'role': 'implements'}]).endswith(
                '\n\nImplements UF-1394'
            )
        )

    def test_each_role_has_its_own_words(self):
        out = body(
            [
                {'key': 'UF-1', 'url': '', 'role': 'implements'},
                {'key': 'UF-2', 'url': '', 'role': 'relates'},
                {'key': 'UF-3', 'url': '', 'role': 'parent'},
            ]
        )
        self.assertIn('Implements UF-1\nRelates to UF-2\nPart of UF-3', out)

    def test_no_issue_leaves_the_body_byte_identical(self):
        plain = _pr_naming(['T-1'], ['Fix login'], 'fix/UF-1394-login')[1]
        for absent in (None, [], 'nonsense', [None, 3]):
            with self.subTest(issue_lines=absent):
                self.assertEqual(body(absent), plain)

    def test_a_malformed_key_or_url_never_reaches_the_body(self):
        out = body(
            [
                {'key': 'ZZ-1 ](javascript:x)', 'url': URL, 'role': 'implements'},
                {'key': 'UF-2', 'url': 'javascript:alert(1)', 'role': 'implements'},
                {'key': 'ZZ-3', 'url': URL, 'role': 'closes'},
            ]
        )
        self.assertNotIn('javascript', out)
        self.assertNotIn('ZZ-1', out)
        self.assertNotIn('ZZ-3', out)
        self.assertIn('Implements UF-2', out)


if __name__ == '__main__':
    unittest.main()
