"""`_pr_naming`'s `pr_title` seam — the control plane's rendered PR title (FB-5 Phase 3 D5).

Why this file exists: `pr_title` can replace the title of EVERY pull request the runner opens,
and until now no test in any suite passed it a value. `services/runner/tests/test_branch_naming.py`
covers the four naming helpers and the audit-body seam, but every one of its `_pr_naming` calls
stops at the 4-argument signature, so the whole override path — including the back-compat
promise that a blank one changes nothing — was live and unexercised.

What is deliberately NOT asserted here: that the override is well-formed. The runner receives a
FINISHED STRING and uses it verbatim by design (D5) — it holds neither the template nor the
variables. So length, whitespace and the conventional/legacy pairing are the CONTROL PLANE's to
guarantee, on both planes (`devtools/branch_naming.py`, `orchestrator/branch_naming/__init__.py`), and
the tests at the bottom pin that the runner does not and will not second-guess them. They are
written as statements about where the responsibility lives, because the tempting "fix" is to add
a guard here, which would make the runner a third copy of rules that already exist twice.

    PYTHONPATH=services python -m unittest runner.tests.test_pr_title_override -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner.main import _job_branch, _pr_naming

# One conventional claim and one legacy claim, reused across the cases below.
CONV_TITLES = ['Add a dark mode toggle', 'Tidy the footer']
LEGACY_TITLES = ['🎉']  # slugs to '' — the predicate `_job_branch` falls back on


class PrTitleOverrideTests(unittest.TestCase):
    """A non-empty `pr_title` replaces the composed title and nothing else."""

    def test_a_rendered_title_replaces_the_composed_one_verbatim(self):
        title, _ = _pr_naming(['T-1'], CONV_TITLES[:1], 'feat/x-j1', None, 'ENG-1234 dark mode')
        self.assertEqual(title, 'ENG-1234 dark mode')

    def test_it_replaces_the_batch_title_too(self):
        """The composed batch form is `feat: <first> (+N more)`; a template renders one string
        for the whole batch and the runner does not re-derive a batch suffix onto it."""
        composed, _ = _pr_naming(['T-1', 'T-2'], CONV_TITLES, 'feat/x-j1')
        self.assertEqual(composed, 'feat: Add a dark mode toggle (+1 more)')
        title, _ = _pr_naming(['T-1', 'T-2'], CONV_TITLES, 'feat/x-j1', None, 'ENG batch')
        self.assertEqual(title, 'ENG batch')

    def test_it_replaces_the_legacy_title_as_well(self):
        title, _ = _pr_naming(['T-1'], LEGACY_TITLES, 'runner/job-1', None, 'ENG-1234')
        self.assertEqual(title, 'ENG-1234')

    def test_the_body_is_untouched_by_the_override(self):
        """R188: the ticket bullets and the `Branch:` line are the runner's OWN provenance.
        `pr_title` replaces the title; a change that let it reach the body would remove the
        only record of which tickets a PR carries."""
        _, plain = _pr_naming(['T-1', 'T-2'], CONV_TITLES, 'feat/x-j1')
        _, over = _pr_naming(['T-1', 'T-2'], CONV_TITLES, 'feat/x-j1', None, 'ENG batch')
        self.assertEqual(over, plain)
        self.assertIn('- T-1: Add a dark mode toggle', over)
        self.assertIn('Branch: `feat/x-j1`', over)

    def test_it_composes_with_an_audit_body_without_either_seam_eating_the_other(self):
        """The two additive seams are independent: the title comes from the control plane's
        template, the appended body from the extension arc. Both arrive on the same claim."""
        title, body = _pr_naming(
            ['T-1'], CONV_TITLES[:1], 'feat/x-j1', 'Reviewed on /pricing.', 'ENG-1234'
        )
        self.assertEqual(title, 'ENG-1234')
        self.assertIn('- T-1: Add a dark mode toggle', body)
        self.assertIn('Branch: `feat/x-j1`', body)
        self.assertIn('Reviewed on /pricing.', body)


class BlankOverrideIsByteIdenticalTests(unittest.TestCase):
    """The back-compat promise: absent or blank, and this function behaves exactly as it did
    before the parameter existed. This is not a nicety — `pr_title` is absent on every older
    control plane and blank for every project that never set a template, which is almost all of
    them, so the untemplated path IS the common path."""

    CASES = (
        ('absent (older control plane)', None),
        ('empty string (no template set)', ''),
        ('whitespace only', '   '),
        ('newlines and tabs only', '\n\t \n'),
    )

    def _identical(self, ticket_ids, titles, branch, audit=None):
        base = _pr_naming(ticket_ids, titles, branch, audit)
        for label, override in self.CASES:
            with self.subTest(case=label):
                self.assertEqual(_pr_naming(ticket_ids, titles, branch, audit, override), base)
        return base

    def test_conventional_single_ticket_is_unchanged(self):
        title, _ = self._identical(['T-1'], CONV_TITLES[:1], 'feat/x-j1')
        self.assertEqual(title, 'feat: Add a dark mode toggle (T-1)')

    def test_conventional_batch_is_unchanged(self):
        title, _ = self._identical(['T-1', 'T-2'], CONV_TITLES, 'feat/x-j1')
        self.assertEqual(title, 'feat: Add a dark mode toggle (+1 more)')

    def test_the_legacy_pair_is_unchanged(self):
        """Blank override + unsluggable title must still give the LEGACY pair — legacy branch
        AND legacy title, never one of each."""
        branch = _job_branch(LEGACY_TITLES, 1)
        self.assertEqual(branch, 'runner/job-1')
        title, _ = self._identical(['T-1'], LEGACY_TITLES, branch)
        self.assertEqual(title, 'Runner batch: T-1')

    def test_an_audit_body_claim_is_unchanged(self):
        _, body = self._identical(['T-1'], CONV_TITLES[:1], 'feat/x-j1', 'Reviewed on /pricing.')
        self.assertIn('Reviewed on /pricing.', body)


class ResponsibilityLivesUpstreamTests(unittest.TestCase):
    """What the runner does NOT do to an override. Each of these is a guarantee the control
    plane owns; they are pinned here so that a future reader who finds the behaviour surprising
    goes and fixes the renderer, rather than adding a second renderer to this module."""

    def test_a_rendered_title_over_a_LEGACY_branch_is_not_repaired_here(self):
        """R24's pairing rule — branch and title both conventional or both legacy, never a
        mix — CANNOT be enforced in the runner. Given an unsluggable first title, `_job_branch`
        falls back to `runner/job-<id>` while a non-empty `pr_title` is still used verbatim, so
        the mix is reachable from here. The guarantee is that the control plane ships an EMPTY
        `pr_title` on exactly the empty-slug predicate — whatever the template names, including
        a template naming no content variable at all. This test pins the seam, not the bug: if
        it ever needs changing, the renderer regressed."""
        branch = _job_branch(LEGACY_TITLES, 7)
        self.assertEqual(branch, 'runner/job-7')
        title, body = _pr_naming(['T-1'], LEGACY_TITLES, branch, None, 'Nightly batch')
        self.assertEqual(title, 'Nightly batch')
        self.assertIn('Branch: `runner/job-7`', body)

    def test_an_over_long_title_is_not_truncated_here(self):
        """The composed title caps the ticket title at 120 chars; an override gets no cap.
        `gh pr create` REFUSES a title over GitHub's limit, which leaves the branch pushed and
        no pull request opened — so the cap has to hold at save time (`validate_pr_title_
        template` rejects a worst-case render) and at render time, both upstream."""
        long_title = 'x' * 400
        title, _ = _pr_naming(['T-1'], CONV_TITLES[:1], 'feat/x-j1', None, long_title)
        self.assertEqual(title, long_title)
        composed, _ = _pr_naming(['T-1'], [('y' * 400)], 'feat/x-j1')
        self.assertEqual(len(composed), len('feat: ') + 120 + len(' (T-1)'))

    def test_interior_whitespace_is_not_collapsed_here(self):
        """The renderer collapses whitespace runs; the runner only strips the ends. A title
        arriving with an interior newline reaches `gh pr create` as written."""
        title, _ = _pr_naming(['T-1'], CONV_TITLES[:1], 'feat/x-j1', None, '  ENG\n\n1234  ')
        self.assertEqual(title, 'ENG\n\n1234')


class SkewedOverrideDoesNotLoseThePullRequestTests(unittest.TestCase):
    """A non-string `pr_title` must not raise.

    It is read as `data.get('pr_title')` off the claim JSON, so a skewed or older control
    plane can put anything there. The call site is inside `deliver_to_github` and runs AFTER
    the work branch is pushed — so an exception here does not fail the job cleanly, it lands
    the commits with no pull request and no title, which is the shape of a delivery outage.
    `sanitize_audit_body` coerces the same class of input for the same reason.
    """

    def _title(self, pr_title):
        title, _ = _pr_naming(['GE-1'], ['Checkout redesign'], 'b', pr_title=pr_title)
        return title

    def test_a_non_string_override_falls_back_instead_of_raising(self):
        composed = 'feat: Checkout redesign (GE-1)'
        for skew in (7, 3.5, True, {'title': 'x'}, ['x'], object()):
            with self.subTest(skew=type(skew).__name__):
                # Never raises; a value that is not usable text yields the composed title.
                self.assertIsInstance(self._title(skew), str)
        # False and 0 are falsy, so they take the `or ''` path and compose exactly as blank does.
        self.assertEqual(self._title(0), composed)
        self.assertEqual(self._title(False), composed)

    def test_the_body_is_unaffected_by_a_skewed_title(self):
        _, body = _pr_naming(['GE-1'], ['Checkout redesign'], 'b', pr_title=7)
        self.assertIn('- GE-1: Checkout redesign', body)
        self.assertIn('Branch: `b`', body)


if __name__ == '__main__':
    unittest.main()
