"""A run nothing verified earns no clean-run credit.

The ReasoningBank credits recalled lessons when a ticket reaches `done` with zero
findings. A review that never reached a verdict leaves that list empty too — so the
credit was being earned by SILENCE, and the lessons that were in the prompt were
reinforced on evidence nobody gathered. Worse than not learning: the number looks
earned.

`review_gate.ReviewCredentialFailure` already made the 401 case loud (R237). The other
two ways a review reaches no verdict — it timed out, or the spawn errored — still
answered `[]`, which is the reviewer saying "I read the diff and found nothing". This
file pins both halves: the review says it did not review, and the credit turns on that.

Run:
    cd services && python3 -m unittest runner.tests.test_review_unverified
"""

import os
import subprocess
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main  # noqa: E402
from runner.lessons_harness import _proc, _review_kwargs  # noqa: E402

review_gate = main._seam_module('review_gate')


class NoVerdictRaisesTest(unittest.TestCase):
    """Both review sites, both non-credential ways of failing."""

    def setUp(self):
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        self.addCleanup(os.environ.pop, 'VARIC_ALLOW_AMBIENT_AUTH', None)

    def _review(self, fn, boom):
        diff = _proc(stdout='diff --git a/x b/x\n+changed\n')
        with (
            mock.patch('runner.main.subprocess.run', return_value=diff),
            mock.patch.object(main, 'run_model', side_effect=boom),
        ):
            return fn(**_review_kwargs(''))

    def test_a_timed_out_review_says_so_instead_of_answering_nothing(self):
        for fn in (main._bughunter_review, main._architect_review):
            with self.subTest(fn=fn.__name__):
                with self.assertRaises(review_gate.ReviewUnavailable):
                    self._review(fn, subprocess.TimeoutExpired('claude', 180))

    def test_a_review_whose_spawn_died_says_so_too(self):
        for fn in (main._bughunter_review, main._architect_review):
            with self.subTest(fn=fn.__name__):
                with self.assertRaises(review_gate.ReviewUnavailable):
                    self._review(fn, OSError('no such binary'))

    def test_the_raise_carries_which_stage_and_why(self):
        with self.assertRaises(review_gate.ReviewUnavailable) as ctx:
            self._review(main._bughunter_review, OSError('no such binary'))
        self.assertIn('bughunter', str(ctx.exception))
        self.assertIn('no such binary', str(ctx.exception))


class VerifiedTravelsSeparatelyTest(unittest.TestCase):
    """`review_passes` reports whether a verdict was reached, alongside the findings."""

    BATCH = types.SimpleNamespace(
        review_model='m',
        base_url='http://x',
        token='t',
        extra_env={},
        claude_creds={},
        review_effort=None,
        worker_effort=None,
        worker_model='m',
        knowledge_block='',
    )
    CFG = {'review': 'bughunter', 'arch_review': None}

    def _run(self, bughunter):
        findings = []
        with (
            mock.patch.object(main, '_BUGHUNTER_PERSONA', 'you are bughunter'),
            mock.patch.object(main, '_bughunter_review', bughunter),
            mock.patch.object(main, '_review_stage_effort', lambda *a: None),
            mock.patch.object(main, '_fix_attempt', lambda *a, **k: None),
            mock.patch.object(main, '_verify_ticket', lambda *a, **k: []),
        ):
            verified = main.review_passes(
                self.BATCH,
                'T-1',
                {'id': 'T-1'},
                self.CFG,
                '/tmp/x',
                'HEAD~1',
                types.SimpleNamespace(files=[]),
                '',
                findings,
            )
        return verified, findings

    def test_a_review_that_answered_nothing_is_VERIFIED_and_clean(self):
        verified, findings = self._run(lambda *a, **k: [])
        self.assertIs(verified, True)
        self.assertEqual(findings, [])

    def test_a_review_that_never_ran_is_NOT_verified(self):
        verified, findings = self._run(
            mock.Mock(side_effect=review_gate.ReviewUnavailable('bughunter review timed out'))
        )
        self.assertIs(verified, False, 'an unrun review still reads as a clean one')
        self.assertEqual(findings, [], 'the fact must travel separately from the findings')

    def test_a_dead_credential_is_not_verified_either(self):
        verified, _ = self._run(
            mock.Mock(side_effect=review_gate.ReviewCredentialFailure('sign-in is dead'))
        )
        self.assertIs(verified, False)

    def test_real_findings_still_come_back_verified(self):
        verified, findings = self._run(lambda *a, **k: ['null deref in Foo'])
        self.assertIs(verified, True)
        self.assertEqual(findings, ['null deref in Foo'])


if __name__ == '__main__':
    unittest.main()
