import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.main import _branch_slug, _job_branch, _naming_type, _pr_naming
from runner.pr_naming import _AUDIT_CAP, sanitize_audit_body


class TestBranchNaming(unittest.TestCase):
    def test_basic_slug(self):
        self.assertEqual(_branch_slug('Add dark mode toggle'), 'add-dark-mode-toggle')
        self.assertEqual(_branch_slug('Fix login 500 error!'), 'fix-login-500-error')

    def test_fix_vs_feat(self):
        fix_titles = [
            'Fix the crash on save',
            'Users report a 500 error',
            'Login fails on Safari',
            'regression in checkout',
        ]
        feat_titles = ['Add dark mode', 'Fixture cleanup', 'Improve performance']
        for title in fix_titles:
            self.assertEqual(_naming_type(title), 'fix', title)
        for title in feat_titles:
            self.assertEqual(_naming_type(title), 'feat', title)
        self.assertEqual(_naming_type(''), 'feat')
        self.assertEqual(_naming_type(None), 'feat')

    def test_unicode_emoji_slug(self):
        self.assertEqual(_branch_slug('🎉🎉🎉'), '')
        self.assertEqual(_branch_slug('héllo wörld'), 'h-llo-w-rld')

    def test_empty_slug(self):
        self.assertEqual(_branch_slug(''), '')
        self.assertEqual(_branch_slug('   '), '')
        self.assertEqual(_branch_slug('---'), '')

    def test_truncation_no_trailing_dash(self):
        # 'word-' * 8 is exactly 40 chars, so the cut lands ON a dash — the
        # rstrip must eat it (39 chars), never return a ref ending in '-'.
        slug = _branch_slug('word ' * 20, max_len=40)
        self.assertLessEqual(len(slug), 40)
        self.assertTrue(slug)
        self.assertFalse(slug.endswith('-'))

    def test_git_ref_illegal_chars(self):
        slug = _branch_slug('weird ~^:?*[\\ ..name//')
        for ch in ' ~^:?*[\\/':
            self.assertNotIn(ch, slug)
        self.assertNotIn('..', slug)
        self.assertTrue(slug)
        self.assertFalse(slug.endswith(('.', '/', '-')))

    def test_job_branch_composition(self):
        self.assertEqual(_job_branch(['Add dark mode toggle'], 42), 'feat/add-dark-mode-toggle-j42')
        self.assertEqual(_job_branch(['Fix login 500 error'], 7), 'fix/fix-login-500-error-j7')

    def test_job_branch_fallbacks(self):
        # Older control plane (no ticket_titles) or unusable titles must keep the
        # legacy per-job branch exactly — the gh pr view idempotency guard and
        # ticket branch-stamping rely on a stable, unique name either way.
        self.assertEqual(_job_branch(None, 5), 'runner/job-5')
        self.assertEqual(_job_branch([], 5), 'runner/job-5')
        self.assertEqual(_job_branch([''], 5), 'runner/job-5')
        self.assertEqual(_job_branch(['🎉'], 5), 'runner/job-5')

    def test_job_branch_uses_first_title_only(self):
        self.assertEqual(_job_branch(['First thing', 'Second thing'], 3), 'feat/first-thing-j3')

    # ── PR title/body ────────────────────────────────────────────────────────
    def test_pr_naming_single_conventional(self):
        self.assertEqual(
            _pr_naming(['GE-1'], ['Add dark mode'], 'feat/add-dark-mode-j1'),
            (
                'feat: Add dark mode (GE-1)',
                '- GE-1: Add dark mode\n\nBranch: `feat/add-dark-mode-j1`',
            ),
        )

    def test_pr_naming_multi_conventional(self):
        title, body = _pr_naming(
            ['GE-1', 'GE-2'], ['Fix login crash', 'Add tests'], 'fix/fix-login-crash-j2'
        )
        self.assertEqual(title, 'fix: Fix login crash (+1 more)')
        self.assertEqual(
            body, '- GE-1: Fix login crash\n- GE-2: Add tests\n\nBranch: `fix/fix-login-crash-j2`'
        )

    def test_pr_naming_titles_shorter_than_ids(self):
        # Every ticket id gets a bullet even when titles is shorter (never zip).
        body = _pr_naming(['GE-1', 'GE-2'], ['Only first'], 'b')[1]
        self.assertTrue(body.startswith('- GE-1: Only first\n- GE-2\n'))

    def test_pr_naming_no_titles_legacy(self):
        title, body = _pr_naming(['GE-1', 'GE-2'], None, 'runner/job-9')
        self.assertEqual(title, 'Runner batch: GE-1, GE-2')
        self.assertEqual(body, '- GE-1\n- GE-2\n\nBranch: `runner/job-9`')

    def test_pr_naming_pairs_with_branch_fallback(self):
        # An unusable (emoji-only) first title must give BOTH the legacy branch
        # and the legacy PR title — same _branch_slug predicate, never a
        # half-conventional mix like 'feat: 🎉🎉 (GE-1)' on runner/job-9.
        self.assertEqual(_job_branch(['🎉🎉'], 9), 'runner/job-9')
        self.assertEqual(_pr_naming(['GE-1'], ['🎉🎉'], 'runner/job-9')[0], 'Runner batch: GE-1')


class TestAuditBody(unittest.TestCase):
    """The audit body (CHROME_EXTENSION_ARCHITECTURE §3.3) rides along on _pr_naming.

    The class above is the regression guard that matters: it exercises the 3-arg call
    that EVERY non-extension run makes, and those expectations are unchanged bytes.
    """

    def test_absent_audit_body_is_byte_identical(self):
        # The contract for every ordinary run: an older control plane (no such key) and
        # a newer one that simply has nothing to say must produce the SAME bytes as the
        # 3-arg call this function shipped with.
        for absent in (None, '', '   ', '\n\n'):
            self.assertEqual(
                _pr_naming(['GE-1'], ['Add dark mode'], 'feat/add-dark-mode-j1', absent),
                _pr_naming(['GE-1'], ['Add dark mode'], 'feat/add-dark-mode-j1'),
                repr(absent),
            )
        self.assertEqual(
            _pr_naming(['GE-1'], ['Add dark mode'], 'feat/add-dark-mode-j1', None)[1],
            '- GE-1: Add dark mode\n\nBranch: `feat/add-dark-mode-j1`',
        )

    def test_audit_body_appended_after_the_runner_provenance(self):
        title, body = _pr_naming(['GE-1'], ['Add dark mode'], 'b', 'Source URL: https://x/y')
        self.assertEqual(title, 'feat: Add dark mode (GE-1)')
        self.assertTrue(body.startswith('- GE-1: Add dark mode\n\nBranch: `b`\n\n---\n\n'))
        self.assertTrue(body.endswith('Source URL: https://x/y'))

    def test_audit_body_capped(self):
        body = _pr_naming(['GE-1'], None, 'b', 'x' * (_AUDIT_CAP * 2))[1]
        self.assertLess(len(body), _AUDIT_CAP + 500)
        self.assertIn('truncated', body)

    def test_markdown_comment_breakout_neutralised(self):
        # An unbalanced <!-- would hide the rest of the audit surface on GitHub.
        out = sanitize_audit_body('visible <!-- everything after this vanished')
        self.assertNotIn('<!--', out)
        self.assertIn('everything after this', out)

    def test_trailer_and_reference_injection_neutralised(self):
        out = sanitize_audit_body('Co-authored-by: Someone <a@b.c>\nCloses #42\nping @octocat\n')
        self.assertNotIn('Co-authored-by:', out)
        self.assertNotIn('#42', out)
        self.assertNotIn('@octocat', out)
        # Neutralised, not deleted — the reviewer still reads the same words.
        self.assertIn('Someone', out)
        self.assertIn('42', out)
        self.assertIn('octocat', out)

    def test_control_characters_stripped(self):
        out = sanitize_audit_body('a\x00b\r\nc\x1b[31md')
        self.assertEqual(out, 'a b\nc[31md'.replace(' ', ''))


if __name__ == '__main__':
    unittest.main()
