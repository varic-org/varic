"""ReasoningBank safe-rollout GATING — runner-side tests for the off/shadow/on slice.

This complements the test_lessons_*.py family (which covers the low-level units:
_fetch in test_lessons_fetch.py, _distill in test_lessons_distill.py, the prompt
builders in test_lessons_prompt.py).
Here we pin the per-mode GATING logic that the slice added to main.py:

  * _run_cell mode resolution (main.py:3334-3338):
      claimed = data.get('reasoningbank_mode') or 'off'   (missing/None → off, back-compat)
      VARIC_REASONINGBANK != '1'  → forced 'off'         (master kill)
      unknown value                 → 'off'                (defensive)
  * _implement_batch per-mode flags (main.py:2839-2842):
      rb_recall  = mode in (shadow, on)
      rb_inject  = mode == 'on'
      rb_capture = mode in (shadow, on)
      rb_distill = mode == 'on' and LESSON_DISTILL == '1'
  * THE invariant (main.py:3010-3026): in SHADOW, recall is fetched and recalled_map is
    populated, but worker_lessons / review_lessons passed to the prompts stay '' — so the
    produced diff is byte-identical to off. inject happens ONLY in 'on'.

The flag/resolution logic lives as inline locals inside the ~200-line _implement_batch /
_run_cell, so it is not importable as a standalone function. Following the established
test_tier_config.py precedent (a documented `_resolve` mirror), we mirror the expressions
here AND add a source-pinning guard (TestSourcePinning) that reads main.py and fails loudly
if the production expressions ever drift from what these mirrors encode. That makes the
mirror a real regression net, not a silent re-implementation.
"""

import inspect
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main

# ───────────────────────── mirrors of the production logic ───────────────────
VALID_MODES = ('off', 'shadow', 'on')


def _resolve_mode(claimed, master_on, *, distill_on=True):
    """Mirror of _run_cell's reasoningbank_mode resolution (main.py:3334-3338).
    claimed may be None / '' / garbage. master_on is (VARIC_REASONINGBANK == '1')."""
    mode = claimed or 'off'
    if not master_on:
        mode = 'off'
    if mode not in VALID_MODES:
        mode = 'off'
    return mode


def _flags(mode, *, distill_on=True):
    """Mirror of _implement_batch's per-mode flags (main.py:2839-2842)."""
    return {
        'rb_recall': mode in ('shadow', 'on'),
        'rb_inject': mode == 'on',
        'rb_capture': mode in ('shadow', 'on'),
        'rb_distill': mode == 'on' and distill_on,
    }


# ───────────────────────── flag truth table ──────────────────────────────────
class TestModeFlagTruthTable(unittest.TestCase):
    """off → all false; shadow → recall+capture only; on → everything (distill respects flag)."""

    def test_off_disables_everything(self):
        self.assertEqual(
            _flags('off'),
            {'rb_recall': False, 'rb_inject': False, 'rb_capture': False, 'rb_distill': False},
        )

    def test_shadow_recall_and_capture_only_never_inject_or_distill(self):
        f = _flags('shadow')
        self.assertTrue(f['rb_recall'], 'shadow must compute recall')
        self.assertTrue(f['rb_capture'], 'shadow must capture (learn invisibly)')
        self.assertFalse(f['rb_inject'], 'shadow must NEVER inject — the whole point')
        self.assertFalse(f['rb_distill'], 'shadow must not distill (kept ~free)')

    def test_shadow_distill_stays_off_even_if_distill_env_on(self):
        # distill is gated on mode==on; LESSON_DISTILL=1 must not flip it on in shadow.
        self.assertFalse(_flags('shadow', distill_on=True)['rb_distill'])

    def test_on_enables_everything_when_distill_on(self):
        self.assertEqual(
            _flags('on', distill_on=True),
            {'rb_recall': True, 'rb_inject': True, 'rb_capture': True, 'rb_distill': True},
        )

    def test_on_distill_respects_lesson_distill_switch(self):
        # mode==on but VARIC_LESSON_DISTILL=0 → distill off; recall/inject/capture still on.
        f = _flags('on', distill_on=False)
        self.assertTrue(f['rb_recall'] and f['rb_inject'] and f['rb_capture'])
        self.assertFalse(f['rb_distill'])

    def test_inject_iff_on(self):
        self.assertEqual([m for m in VALID_MODES if _flags(m)['rb_inject']], ['on'])

    def test_capture_iff_shadow_or_on(self):
        self.assertEqual([m for m in VALID_MODES if _flags(m)['rb_capture']], ['shadow', 'on'])

    def test_recall_iff_shadow_or_on(self):
        self.assertEqual([m for m in VALID_MODES if _flags(m)['rb_recall']], ['shadow', 'on'])


# ───────────────────────── _run_cell mode resolution ─────────────────────────
class TestModeResolution(unittest.TestCase):
    """master-kill, missing key (back-compat), and garbage value all funnel to a safe mode."""

    def test_known_modes_pass_through_when_master_on(self):
        for mode in VALID_MODES:
            self.assertEqual(_resolve_mode(mode, master_on=True), mode)

    def test_missing_key_treated_as_off(self):
        # Older control plane omits the key → data.get(...) is None → 'off' (no crash).
        self.assertEqual(_resolve_mode(None, master_on=True), 'off')

    def test_empty_string_treated_as_off(self):
        self.assertEqual(_resolve_mode('', master_on=True), 'off')

    def test_master_kill_forces_off_for_every_claimed_mode(self):
        # VARIC_REASONINGBANK != '1' overrides EVERYTHING, including a claimed 'on'.
        for mode in ('off', 'shadow', 'on'):
            self.assertEqual(_resolve_mode(mode, master_on=False), 'off')

    def test_garbage_claimed_mode_is_off_not_crash(self):
        for junk in (
            'ON',
            'Shadow',
            'enabled',
            'true',
            '1',
            'shadow ',
            ' on',
            'inject',
            '日本語',
            '🚀',
            'shadow;DROP',
            0,
            123,
        ):
            self.assertEqual(
                _resolve_mode(junk, master_on=True), 'off', f'garbage {junk!r} must resolve to off'
            )

    def test_master_kill_beats_garbage_too(self):
        self.assertEqual(_resolve_mode('garbage', master_on=False), 'off')


# ── THE invariant: shadow injects NOTHING (byte-identical to off) ─────────────
def _recall_site(
    mode,
    *,
    fetched_worker='- [avoid] do X',
    fetched_review='- [avoid] avoid Y',
    recalled_ids=(1, 2, 3),
):
    """Faithful replica of the recall site (main.py:3007-3026): initial empties, recall
    gated on rb_recall, assignment gated ONLY on rb_inject, recalled_map populated on recall.
    Returns (worker_lessons, review_lessons, recalled_map) exactly as the runner computes them.
    The two _fetch_lessons calls are represented by the fetched_* params (their fail-soft
    behavior is covered in test_lessons_fetch.py)."""
    f = _flags(mode)
    rb_recall, rb_inject = f['rb_recall'], f['rb_inject']

    worker_lessons, recalled_ids_out = ('', [])
    review_lessons = ''
    recalled_map = {}
    if rb_recall:
        recalled_ids_out = list(recalled_ids)
        if rb_inject:
            worker_lessons, review_lessons = fetched_worker, fetched_review
        if recalled_ids_out:
            recalled_map['T1'] = recalled_ids_out
    return worker_lessons, review_lessons, recalled_map


class TestShadowInjectsNothing(unittest.TestCase):
    """The ONE invariant: in shadow, the strings handed to the worker/reviewers are '',
    even though recall ran and recalled_map is populated. off == shadow at the prompt
    boundary (byte-identical diff); on is the only mode that injects."""

    def test_shadow_passes_empty_strings_to_prompts(self):
        worker, review, recalled = _recall_site('shadow')
        self.assertEqual(worker, '', 'shadow LEAKED a worker lesson into the prompt')
        self.assertEqual(review, '', 'shadow LEAKED a review lesson into the prompt')

    def test_shadow_still_populates_recalled_map(self):
        # Recall IS computed in shadow (it must be measured) — just never injected.
        _, _, recalled = _recall_site('shadow')
        self.assertEqual(recalled, {'T1': [1, 2, 3]})

    def test_shadow_prompt_strings_byte_identical_to_off(self):
        # The load-bearing equality: same (empty) strings into the prompts as 'off'.
        off_worker, off_review, _ = _recall_site('off')
        sh_worker, sh_review, _ = _recall_site('shadow')
        self.assertEqual((sh_worker, sh_review), (off_worker, off_review))
        self.assertEqual((sh_worker, sh_review), ('', ''))

    def test_off_does_not_even_compute_recall(self):
        worker, review, recalled = _recall_site('off')
        self.assertEqual((worker, review), ('', ''))
        self.assertEqual(recalled, {}, 'off must make NO recall call / populate nothing')

    def test_on_is_the_only_mode_that_injects(self):
        worker, review, recalled = _recall_site('on')
        self.assertEqual(worker, '- [avoid] do X')
        self.assertEqual(review, '- [avoid] avoid Y')
        self.assertEqual(recalled, {'T1': [1, 2, 3]})

    def test_shadow_empty_even_when_fetch_returns_text(self):
        # Adversarial: even if recall returns a fat lesson block, shadow must not inject it.
        worker, review, _ = _recall_site(
            'shadow', fetched_worker='X' * 10_000, fetched_review='Y' * 10_000
        )
        self.assertEqual(worker, '')
        self.assertEqual(review, '')


# ── source-pinning: the mirrors above must match production, or fail loudly ───
class TestSourcePinning(unittest.TestCase):
    """The mirrors in this file only have value if they track main.py. Read the actual
    source and assert the production expressions are present verbatim — if someone changes
    the gating (e.g. makes shadow inject, or drops the master-kill), these break."""

    @classmethod
    def setUpClass(cls):
        # main.py AND its seam siblings: the gating expressions this mirrors are being
        # lifted out of _implement_batch's closure one at a time, and a guard that names
        # one file stops guarding the moment the code moves — quietly, because a missing
        # string reads exactly like a deleted expression.
        cls.src = '\n'.join(
            inspect.getsource(m)
            for m in (
                main,
                main._lessons_mod,
                main._gates_mod,
                main._fastpath_mod,
                main._chain_mod,
                main._chainsteps_mod,
                main._chaincontext_mod,
            )
        )

    def _assert_contains(self, needle, why):
        # `batch.`/`shared.` are stripped from both sides. The flags moved from locals of
        # `_implement_batch` to fields of `chaincontext.BatchConfig` when run_chain was
        # lifted, and these pins are about the RULE ('inject is gated on rb_inject'), not
        # about whether the flag is spelled as a local or as a config field. Re-pinning the
        # qualifier would red the suite for a rewrite it agrees with, which is how people
        # learn to edit the test.
        squash = lambda s: re.sub(r'\b(?:batch|shared)\.', '', re.sub(r'\s+', ' ', s))  # noqa: E731
        self.assertIn(squash(needle), squash(self.src), why)

    def test_flag_expressions_present_verbatim(self):
        self._assert_contains(
            "rb_recall = reasoningbank_mode in ('shadow', 'on')", 'rb_recall expression drifted'
        )
        self._assert_contains(
            "rb_inject = reasoningbank_mode == 'on'",
            'rb_inject expression drifted — shadow may now inject!',
        )
        self._assert_contains(
            "rb_capture = reasoningbank_mode in ('shadow', 'on')", 'rb_capture expression drifted'
        )
        self._assert_contains(
            "rb_distill = reasoningbank_mode == 'on' and LESSON_DISTILL == '1'",
            'rb_distill expression drifted',
        )

    def test_resolution_logic_present(self):
        self._assert_contains(
            "reasoningbank_mode = data.get('reasoningbank_mode') or 'off'", 'claim default drifted'
        )
        self._assert_contains("if REASONINGBANK != '1':", 'master-kill guard drifted')
        self._assert_contains(
            "if reasoningbank_mode not in ('off', 'shadow', 'on'):", 'unknown-mode guard drifted'
        )

    def test_inject_is_gated_on_rb_inject_at_recall_site(self):
        # The assignment of fetched lessons must sit behind `if rb_inject:`. If that guard
        # is removed, shadow would inject — the cardinal sin. Pin the exact two-line shape.
        self._assert_contains(
            'if rb_inject: worker_lessons, review_lessons = fetched_worker, fetched_review',
            'inject is no longer gated on rb_inject — shadow may leak into prompts!',
        )

    def test_worker_lessons_initialized_empty_before_recall(self):
        # The empty-string defaults are what make off/shadow byte-identical. Pin them.
        self._assert_contains(
            "worker_lessons, recalled_ids = ('', [])", 'worker_lessons no longer defaults to empty'
        )
        self._assert_contains("review_lessons = ''", 'review_lessons no longer defaults to empty')

    def test_capture_and_recall_gated_on_their_flags(self):
        # off → zero /runner/lessons/ calls; shadow/on → capture POST runs. Pin the gates.
        self._assert_contains('if rb_recall:', 'recall is no longer gated — off may call the API')
        self._assert_contains('if rb_capture:', 'capture is no longer gated — off may POST lessons')
        self._assert_contains('if rb_distill:', 'distill is no longer gated on rb_distill')


# ── the same rules, RUN rather than read (possible since run_chain was lifted) ─────
class TestShadowNeverInjects(unittest.TestCase):
    """`chainsteps.recall_lessons` driven directly — the source pins above are text.

    A text pin cannot tell a renamed variable from a changed behaviour and says nothing
    at all once the code moves; it was the only option while this logic lived inside a
    658-line closure. It is callable now, so the cardinal rule — SHADOW MUST NOT INJECT —
    is checked by calling it and looking at what comes back.
    """

    def _recall(self, **over):
        seen = {}

        def fetch(base_url, headers, agent='', kind='', tags='', paths='', count_hit=True):
            seen.setdefault('calls', []).append(kind)
            return ('LESSON TEXT', ['L-1'])

        batch = _batch_for_recall(**over)
        shared = main.SharedState()
        with mock.patch.object(main, '_fetch_lessons', fetch):
            worker, review = main.recall_lessons(batch, shared, 'T-1', {'title': 'x'}, 'codezilla')
        return worker, review, shared, seen

    def test_shadow_computes_recall_but_returns_nothing_for_the_prompts(self):
        worker, review, shared, seen = self._recall(rb_recall=True, rb_inject=False)
        self.assertEqual((worker, review), ('', ''), 'SHADOW LEAKED LESSONS INTO THE PROMPTS')
        self.assertTrue(seen['calls'], 'shadow must still COMPUTE the recall')
        self.assertEqual(
            shared.recalled_map['T-1'], ['L-1'], 'shadow must record what it would have injected'
        )

    def test_on_injects(self):
        worker, review, _, _ = self._recall(rb_recall=True, rb_inject=True)
        self.assertEqual((worker, review), ('LESSON TEXT', 'LESSON TEXT'))

    def test_off_never_calls_the_api_at_all(self):
        worker, review, shared, seen = self._recall(rb_recall=False, rb_inject=False)
        self.assertEqual((worker, review), ('', ''))
        self.assertEqual(seen.get('calls', []), [], 'off reached the lessons API')
        self.assertEqual(shared.recalled_map, {})


def _batch_for_recall(**over):
    kw = dict(
        branch='b',
        job_num='j1',
        first_job_id=1,
        worktree_path='/tmp',
        single=True,
        base_url='http://x',
        token='t',
        headers={},
        tickets={},
        job_for_ticket={},
        knowledge_block='',
        plan_block='',
        rulebook_export='',
        responsive_profile=None,
        claim_domain_tag='',
        stream_name='',
        model_config={},
        worker_model='m',
        review_model='r',
        worker_effort=None,
        review_effort=None,
        extra_env={},
        claude_creds=None,
        reasoningbank_mode='shadow',
        rb_recall=True,
        rb_inject=False,
        rb_capture=True,
        rb_distill=False,
        distill_model='',
        packs_on=False,
    )
    kw.update(over)
    return main.BatchConfig(**kw)


if __name__ == '__main__':
    unittest.main()
