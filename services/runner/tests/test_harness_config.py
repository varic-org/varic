import inspect
import re
import unittest

from runner import main as rm
from runner.main import _harness_to_config

OPUS, SONNET, HAIKU = 'claude-opus-4-8', 'claude-sonnet-4-6', 'claude-haiku-4-5-20251001'
PICKED = {'worker_model': 'gpt-5.6-sol', 'review_model': 'gemini-3.6-flash'}


class TestHarnessConfig(unittest.TestCase):
    def test_full_harness_maps(self):
        harness = {
            'name': 'custom',
            'worker_model': OPUS,
            'review_model': OPUS,
            'premap_enabled': True,
            'arch_review_enabled': True,
            'agent_models': {'sherlock': HAIKU},
        }
        cfg = _harness_to_config(harness)
        self.assertEqual(cfg['worker'], OPUS)
        self.assertEqual(cfg['review_model'], OPUS)
        self.assertEqual(cfg['review'], 'bughunter')
        self.assertEqual(cfg['premap'], 'sherlock')
        self.assertEqual(cfg['arch_review'], 'architect')
        self.assertEqual(cfg['agent_models'], {'sherlock': HAIKU})

    def test_premap_and_arch_toggles_off(self):
        for flags in ({'premap_enabled': False, 'arch_review_enabled': False}, {}):
            cfg = _harness_to_config({**PICKED, **flags})
            self.assertIsNone(cfg['premap'])
            self.assertIsNone(cfg['arch_review'])

    def test_agent_models_override_or_inherit(self):
        cfg = _harness_to_config({**PICKED, 'agent_models': {'bughunter': OPUS}})
        # The call-site expression: per-agent override wins, else the REVIEW model.
        self.assertEqual(
            (cfg.get('agent_models') or {}).get('bughunter') or cfg['review_model'], OPUS
        )
        self.assertEqual(
            (cfg.get('agent_models') or {}).get('sherlock') or cfg['review_model'],
            'gemini-3.6-flash',
        )

    def test_agent_models_filters_junk(self):
        cfg = _harness_to_config(
            {
                **PICKED,
                'agent_models': {
                    'sherlock': '',
                    'bughunter': 123,
                    'architect': OPUS,
                    'stranger': SONNET,
                },
            }
        )
        self.assertEqual(cfg['agent_models'], {'architect': OPUS})

    def test_the_selected_models_are_the_only_models(self):
        cfg = _harness_to_config({**PICKED, 'agent_models': 'nope'})
        self.assertEqual((cfg['worker'], cfg['review_model']), ('gpt-5.6-sol', 'gemini-3.6-flash'))
        self.assertEqual(cfg['agent_models'], {})


class TestHarnessResolution(unittest.TestCase):
    def test_harness_wins_over_tier(self):
        """R40: the harness the claim carries is the run's models; an old claim's
        `intelligence_level` names none (R577: no tier table to fall back on)."""
        cfg = _harness_to_config({**PICKED, 'intelligence_level': 'low', 'worker_model': OPUS})
        self.assertEqual((cfg['worker'], cfg['review_model']), (OPUS, 'gemini-3.6-flash'))


class NoTierModelsTest(unittest.TestCase):
    def test_the_runner_names_no_model_of_its_own(self):
        """A claim names its models or is refused (R577); no tier table, no constant."""
        for gone in ('TIER_CONFIG', 'DEFAULT_TIER', 'HAIKU', 'SONNET', 'OPUS'):
            self.assertFalse(hasattr(rm, gone), gone)
        for gone in ('WORKER_MODEL', 'ESCALATION_MODEL', 'LESSON_DISTILL_MODEL'):
            self.assertFalse(hasattr(rm, gone), gone)

    def test_every_model_taking_stage_requires_one(self):
        stages = (
            rm._run_worker,
            rm._rebase_with_review_model,
            rm._legacy_orchestrator_run,
            rm._run_fast_path,
            rm._claude_resolve_file,
            rm._implement_batch,
        )
        for fn in stages:
            sig = inspect.signature(fn)
            name = 'model_config' if 'model_config' in sig.parameters else 'model'
            self.assertIs(sig.parameters[name].default, inspect.Parameter.empty, fn.__name__)


def _runner_family_source() -> str:
    """main.py plus the siblings its closures were lifted into, with the `batch.` /
    `shared.` qualifiers stripped.

    A pin that names one file stops guarding the moment the code moves — quietly, because
    a missing string reads exactly like a deleted expression. `run_chain` (658 lines) went
    to `runner/chain.py` and four of its steps to `runner/chainsteps.py`; the locals they
    read became fields of `chaincontext.BatchConfig`, so `worker_model` is spelled
    `batch.worker_model` there and means the same thing.
    """
    import inspect

    src = '\n'.join(
        inspect.getsource(m) for m in (rm, rm._chain_mod, rm._chainsteps_mod, rm._chaincontext_mod)
    )
    return re.sub(r'\b(?:batch|shared)\.', '', src)


class NoModelEscalationTest(unittest.TestCase):
    """The harness's chosen model IS the model.

    review_model used to be resolved into an `escalation` slot that drove FOUR
    unrelated jobs: the reviewer, the pre-map, the fix loop's later attempts, and a
    retry-on-a-stronger-model when the worker came back BLOCKED. That last one
    assumed a block meant the model was not capable enough. It rarely does — infra
    blocks already fail-fast, and an ambiguous ticket or a prompt that lied about a
    precondition fails identically on a bigger model (proven the same day: two live
    failures were prompt defects, and the more literal model obeyed the impossible
    instruction MORE faithfully). One field, four meanings, and a name covering one
    of them was also just confusing.

    Now: IMPLEMENTATION (worker, re-roll, fix attempts, fast path) uses worker_model.
    JUDGMENT (bughunter, architect, sherlock, conflict rebase) uses review_model."""

    def test_the_retry_ladder_cannot_take_a_second_model(self):
        import inspect

        params = list(inspect.signature(rm._retry_blocked_ticket).parameters)
        self.assertIn('worker_model', params)
        self.assertNotIn('escalation_model', params)

    def test_the_reroll_uses_the_workers_own_model(self):
        # Whitespace-STRIPPED on both sides: the re-roll's call site is a multi-line
        # argument list, so the pin is on the argument ORDER, not on where the newlines
        # happen to fall.
        squash = lambda s: re.sub(r'\s+', '', s)  # noqa: E731
        src = squash(inspect.getsource(rm._retry_blocked_ticket))
        self.assertIn(squash('extra_env, worker_model'), src)
        self.assertNotIn('escalation_model', src)

    def test_fixing_review_findings_is_implementation_work(self):
        """The fix loop edits files, so it runs on the worker model — it used to
        jump to the stronger one on later attempts, the same rejected assumption.

        Read the runner FAMILY, not one file: the fix ladder moved into `runner/chain.py`
        when `run_chain` was lifted out of `_implement_batch`, and a text pin naming a
        single file goes SILENT the moment that happens — it cannot tell "the rule was
        deleted" from "the file was split". `batch.` is stripped because the worker model
        is a `BatchConfig` field there rather than a local; the rule is about which model
        reaches the fix attempt, and `test_chain.py` now asserts that by RUNNING it
        (`test_fixing_is_implementation_work_and_uses_the_worker_model`)."""
        body = _runner_family_source()
        self.assertIn('fix_model = worker_model', body)
        self.assertNotIn('fix_model = worker_model if attempt == 0 else', body)

    def test_the_word_escalation_is_gone_from_behaviour(self):
        """A name that lies is how this got confusing in the first place."""
        body = _runner_family_source()
        self.assertNotIn('escalation_model', body)
        self.assertNotIn("'escalation'", body)

    def test_review_personas_default_to_the_review_model(self):
        # Whitespace-STRIPPED on both sides: the formatter puts the lookup's argument on
        # its own line, so the pin has to be about the expression, not its line breaks.
        squash = lambda s: re.sub(r'\s+', '', s)  # noqa: E731
        body = squash(_runner_family_source())
        for persona in ('bughunter', 'architect', 'sherlock'):
            self.assertIn(
                squash(f"get('{persona}') or review_model"),
                body,
                f'{persona} must default to the review model',
            )


if __name__ == '__main__':
    unittest.main()
