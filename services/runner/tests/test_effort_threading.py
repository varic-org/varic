"""FB-19: per-slot reasoning effort travels harness wire dict → run config →
run_model's `effort` kwarg (which runtime_codex turns into
-c model_reasoning_effort; dialects with no knob drop it in run_model)."""

import inspect
import unittest
from unittest import mock

from runner import main as rm
from runner.main import _harness_to_config


class HarnessEffortMappingTest(unittest.TestCase):
    def test_efforts_carried_from_wire(self):
        cfg = _harness_to_config(
            {
                'worker_model': 'gpt-5.6-luna',
                'review_model': 'gpt-5.6-terra',
                'worker_effort': 'low',
                'review_effort': 'xhigh',
            }
        )
        self.assertEqual(cfg['worker_effort'], 'low')
        self.assertEqual(cfg['review_effort'], 'xhigh')

    def test_none_level_threads_verbatim_not_as_unset(self):
        # 'none' is a real 5.6 codex level (live-proven 2026-08-10, "no
        # reasoning") — the wire string must survive to the config, never be
        # conflated with an unset effort.
        cfg = _harness_to_config(
            {
                'worker_model': 'gpt-5.6-luna',
                'review_model': 'gpt-5.6-terra',
                'worker_effort': 'none',
            }
        )
        self.assertEqual(cfg['worker_effort'], 'none')
        self.assertIsNone(cfg['review_effort'])

    def test_missing_or_junk_efforts_become_none(self):
        picked = {'worker_model': 'gpt-5.6-sol', 'review_model': 'gpt-5.6-sol'}
        for efforts in ({}, {'worker_effort': ''}, {'worker_effort': 7, 'review_effort': []}):
            harness = {**picked, **efforts}
            cfg = _harness_to_config(harness)
            self.assertIsNone(cfg['worker_effort'], harness)
            self.assertIsNone(cfg['review_effort'], harness)


class EffortReachesRunModelTest(unittest.TestCase):
    @mock.patch.object(rm, 'run_model')
    def test_fast_path_passes_worker_effort(self, mock_run_model):
        mock_run_model.return_value = mock.Mock(text='', lines=[])
        # Unparseable output → returns None; the assertion is on the SEAM.
        rm._run_fast_path(
            {'id': 'T1', 'raw_markdown': 'x'},
            '/tmp',
            [('a.py', 'pass')],
            'gpt-5.6-luna',
            {},
            effort='high',
        )
        self.assertEqual(mock_run_model.call_count, 1)
        self.assertEqual(mock_run_model.call_args.kwargs.get('effort'), 'high')

    @mock.patch.object(rm, 'run_model')
    def test_fix_attempt_passes_effort(self, mock_run_model):
        mock_run_model.return_value = mock.Mock(text='', lines=[])
        rm._fix_attempt(
            {'id': 'T1'},
            ['lint fail'],
            '/tmp',
            'http://x',
            'tok',
            'gpt-5.6-luna',
            {},
            effort='medium',
        )
        self.assertEqual(mock_run_model.call_args.kwargs.get('effort'), 'medium')


class EffortSeamSignatureTest(unittest.TestCase):
    def test_stage_helpers_accept_effort(self):
        for fn in (
            rm._run_fast_path,
            rm._run_worker,
            rm._retry_blocked_ticket,
            rm._fix_attempt,
            rm._sherlock_premap,
            rm._bughunter_review,
            rm._architect_review,
            rm._rebase_with_review_model,
        ):
            self.assertIn('effort', inspect.signature(fn).parameters, fn.__name__)


class ReviewStageEffortGateTest(unittest.TestCase):
    """FB-19 identity gate: review_effort belongs to the REVIEW MODEL — a stage
    overridden to a different model runs with no effort pin."""

    def test_stage_on_review_model_gets_review_effort(self):
        self.assertEqual(
            rm._review_stage_effort('gpt-5.6-terra', 'gpt-5.6-terra', 'xhigh'), 'xhigh'
        )

    def test_stage_overridden_to_other_model_gets_none(self):
        self.assertIsNone(rm._review_stage_effort('claude-opus-4-8', 'gpt-5.6-terra', 'xhigh'))
        self.assertIsNone(rm._review_stage_effort('gpt-5.6-terra', 'gpt-5.6-terra', None))


if __name__ == '__main__':
    unittest.main()
