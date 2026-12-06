"""Slice 3 (QM_SLICE_3_CATALOG.md): the lockstep, and the values it freezes.

`services/model_catalog.json` is the single source; three generated copies are
written from it. This module is the gate that says so: `gen_model_catalog.py
--check` runs for real (the lockstep is ENFORCED, not hoped), all three copies are
compared row for row, and the ids/names/order stored harnesses reference are
pinned as literals so a drift is a red test rather than an unresolvable harness.
The per-row invariants `--check` also enforces — every laddered row declares a
default on its own ladder, `thinking-always` belongs to exactly one row — live
here for the same reason: they are what `validate()` checks, so the test that
proves the gate FIRES belongs beside the test that runs it.

No network, no Django. Run: python3 -m unittest test_model_catalog_lockstep
"""

import importlib.util
import os
import subprocess
import sys
import unittest

from model_catalog_harness import ROOT, SERVICES, _load_backend_gen

from llm_core.catalog import model_catalog_gen as gen


class LockstepTest(unittest.TestCase):
    def test_generated_copies_match_the_json(self):
        r = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, 'infra', 'scripts', 'gen_model_catalog.py'),
                '--check',
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, 0, f'catalog drift:\n{r.stderr}{r.stdout}')

    def test_all_sides_carry_identical_rows(self):
        backend = _load_backend_gen()
        self.assertEqual(backend.MODEL_CATALOG, gen.MODEL_CATALOG)
        runner_path = os.path.join(SERVICES, 'runner', 'model_catalog_gen.py')
        spec = importlib.util.spec_from_file_location('runner_model_catalog_gen', runner_path)
        runner_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner_mod)
        self.assertEqual(runner_mod.MODEL_CATALOG, gen.MODEL_CATALOG)


class NamespaceTest(unittest.TestCase):
    """A reserved id namespace (the JSON's `namespaces`) is a prefix with one meaning."""

    def test_a_namespace_is_no_rows_provider_and_not_the_own_server(self):
        taken = {m['provider'] for m in gen.MODEL_CATALOG} | {gen.ENDPOINT_PROVIDER}
        self.assertTrue(gen.NAMESPACES)
        self.assertFalse(taken & set(gen.NAMESPACES))


class GoldenValuesTest(unittest.TestCase):
    """The three Anthropic rows are the regression guard: they existed before the
    catalog was introduced and their ids/names/ORDER must never drift, because
    stored harnesses reference those ids. GPT rows were added deliberately
    (2026-08-05) and are asserted as an addition, not a replacement."""

    # Fable 5 leads (frontier); the three original rows keep their relative
    # order because stored harnesses reference those ids.
    CLAUDE = [
        ('claude-fable-5', 'Fable 5'),
        ('claude-opus-4-8', 'Opus 4.8'),
        ('claude-sonnet-4-6', 'Sonnet 4.6'),
        ('claude-haiku-4-5-20251001', 'Haiku 4.5'),
    ]
    OPENAI = [
        ('gpt-5.6-sol', 'GPT-5.6 Sol'),
        ('gpt-5.6-terra', 'GPT-5.6 Terra'),
        ('gpt-5.6-luna', 'GPT-5.6 Luna'),
    ]
    # Google rows added 2026-08-07 (dialect `pi` since 2026-11-04), and NOT selectable —
    # cataloged so dispatch can route an explicit id, invisible to every picker
    # and to provider resolution until the live corpus is green. ONLY ids proven to answer
    # a real prompt live are here — the pro models (gemini-3.1-pro-preview,
    # gemini-2.5-pro) HANG on a trivial prompt on an unbilled key and are
    # deliberately absent rather than cataloged on the strength of their names.
    GOOGLE = [
        ('gemini-3.1-pro-preview', 'Gemini 3.1 Pro'),
        ('gemini-3.6-flash', 'Gemini 3.6 Flash'),
        ('gemini-3.5-flash-lite', 'Gemini 3.5 Flash Lite'),
    ]

    def test_backend_tuple_view_unchanged(self):
        backend = _load_backend_gen()
        rows = [(m['id'], m['name']) for m in backend.SELECTABLE]
        self.assertEqual(rows[:4], self.CLAUDE)
        self.assertEqual(rows, self.CLAUDE + self.OPENAI + self.GOOGLE)

    def test_workflow_alias_map_unchanged(self):
        self.assertEqual(
            gen.aliases(),
            {
                'fable': 'claude-fable-5',
                'opus': 'claude-opus-4-8',
                'sonnet': 'claude-sonnet-4-6',
                'haiku': 'claude-haiku-4-5-20251001',
            },
        )

    def test_auxiliary_per_provider(self):
        # The cheap same-provider model for side work (classify, distill), so a
        # GPT project doesn't fall back to billing Anthropic for its metadata.
        self.assertEqual(gen.auxiliary_model('anthropic'), 'claude-haiku-4-5-20251001')
        self.assertEqual(gen.auxiliary_model('openai'), 'gpt-5.6-luna')
        self.assertIsNone(gen.auxiliary_model('nobody'))


class LadderInvariantTest(unittest.TestCase):
    """The picker's dial is ALWAYS armed — no unset state, no Clear. That only works if
    every laddered row declares a default the UI can fall back to, and if that
    default is a real member of its own ladder. Enforced here AND in
    gen_model_catalog.py --check, so a row that forgets its default fails the
    build rather than silently rendering an unset dial on a user's screen."""

    def test_every_laddered_row_declares_a_default_on_its_own_ladder(self):
        for row in gen.MODEL_CATALOG:
            levels = row.get('reasoning_levels') or []
            if not levels:
                continue
            with self.subTest(model=row['id']):
                dflt = row.get('default_reasoning_level')
                self.assertTrue(dflt, f'{row["id"]} has a ladder but no default_reasoning_level')
                self.assertIn(
                    dflt, levels, f'{row["id"]} default {dflt!r} is not on its own ladder'
                )

    def test_ladderless_rows_declare_no_default(self):
        for row in gen.MODEL_CATALOG:
            if row.get('reasoning_levels'):
                continue
            with self.subTest(model=row['id']):
                self.assertFalse(
                    row.get('default_reasoning_level'),
                    f'{row["id"]} has no ladder but declares a default',
                )

    def test_validate_rejects_a_bad_row(self):
        """Proves the gate FIRES rather than trivially passing on a clean catalog."""
        path = os.path.join(ROOT, 'infra', 'scripts', 'gen_model_catalog.py')
        spec = importlib.util.spec_from_file_location('gen_model_catalog_script', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.validate(gen.MODEL_CATALOG), [])
        # missing default
        self.assertTrue(mod.validate([{'id': 'x', 'reasoning_levels': ['low']}]))
        # default off its own ladder
        self.assertTrue(
            mod.validate(
                [{'id': 'x', 'reasoning_levels': ['low'], 'default_reasoning_level': 'high'}]
            )
        )
        # default on a ladder-less row
        self.assertTrue(mod.validate([{'id': 'x', 'default_reasoning_level': 'high'}]))


class ThinkingAlwaysTest(unittest.TestCase):
    """`thinking-always` drives the picker's "Always thinks" indicator, which is
    an assertion about the model printed as plain text. It is a VERIFIED FACT
    (the Anthropic API rejects thinking:{type:'disabled'} on Fable 5), never an
    inference from "has a ladder but no thinking-toggle" — that shape also
    describes the three GPT rows, which do not always think. This test is the
    guard against the indicator silently spreading to a row it would lie about."""

    def test_only_fable_5_always_thinks(self):
        rows = [
            m['id'] for m in gen.MODEL_CATALOG if 'thinking-always' in (m.get('capabilities') or ())
        ]
        self.assertEqual(rows, ['claude-fable-5'])

    def test_no_row_claims_both_always_and_a_toggle(self):
        for row in gen.MODEL_CATALOG:
            caps = row.get('capabilities') or ()
            with self.subTest(model=row['id']):
                self.assertFalse(
                    'thinking-always' in caps and 'thinking-toggle' in caps,
                    f'{row["id"]} cannot both always think and be toggleable',
                )


if __name__ == '__main__':
    unittest.main()
