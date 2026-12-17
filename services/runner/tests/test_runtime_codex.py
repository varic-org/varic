"""Slice 8 (QM_SLICE_8_CODEX.md): the Codex adapter, tested against fixture JSONL
(event shapes verified against the official docs 2026-08-05) and a stubbed
subprocess — no real binary, no network. The spike validates the fixtures against
the pinned binary before any exposure.

Run: python3 -m unittest runner.tests.test_runtime_codex
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import runtime as rt
    import runtime_codex as cx
except ImportError:
    from runner import runtime as rt
    from runner.runtime import codex as cx


TURN_DONE = (
    json.dumps(
        {
            'type': 'turn.completed',
            'usage': {
                'input_tokens': 24763,
                'cached_input_tokens': 24448,
                'output_tokens': 122,
                'reasoning_output_tokens': 0,
            },
        }
    )
    + '\n'
)
MSG = (
    json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'all done'}})
    + '\n'
)
TURN_FAILED = (
    json.dumps({'type': 'turn.failed', 'error': {'message': 'stream error: 401 unauthorized'}})
    + '\n'
)


class ProfileTest(unittest.TestCase):
    def test_cost_reporting_deliberately_absent(self):
        # Codex events carry tokens only — cost on results is seam-DERIVED, and
        # the profile must not claim the runtime reports it.
        self.assertFalse(cx.PROFILE.can('cost-reporting'))
        self.assertTrue(cx.PROFILE.can('reasoning-effort'))

    def test_registered(self):
        self.assertIs(rt.get_runtime('codex'), cx.RUNTIME)


class JailTest(unittest.TestCase):
    def test_env_jail_exact_contents(self):
        source = {
            'PATH': '/usr/bin',
            'OPENAI_API_KEY': 'sk-LEAK',
            'HOME': '/Users/real',
            'OPENAI_BASE_URL': 'https://proxy.example',
        }
        env = cx.codex_child_env(source, '/tmp/j')
        self.assertEqual(env['HOME'], '/tmp/j')
        self.assertEqual(env['CODEX_HOME'], '/tmp/j/codex-home')
        self.assertEqual(env['OPENAI_BASE_URL'], 'https://proxy.example')
        # The key must NOT ride the env — auth travels as auth.json in the jail.
        self.assertNotIn('OPENAI_API_KEY', env)

    def test_auth_json_written_0600_apikey_mode(self):
        jail = tempfile.mkdtemp(prefix='cx-test-')
        try:
            home = cx.prepare_codex_home(jail, 'sk-test-KEY')
            auth = os.path.join(home, 'auth.json')
            data = json.load(open(auth))
            self.assertEqual(data, {'auth_mode': 'apikey', 'OPENAI_API_KEY': 'sk-test-KEY'})
            mode = stat.S_IMODE(os.stat(auth).st_mode)
            self.assertEqual(mode, 0o600)
        finally:
            import shutil

            shutil.rmtree(jail, ignore_errors=True)

    def test_no_key_no_auth_file(self):
        jail = tempfile.mkdtemp(prefix='cx-test-')
        try:
            home = cx.prepare_codex_home(jail, '')
            self.assertFalse(os.path.exists(os.path.join(home, 'auth.json')))
        finally:
            import shutil

            shutil.rmtree(jail, ignore_errors=True)


class BuildCmdTest(unittest.TestCase):
    def test_every_call_switches_off_codex_background_features(self):
        # A fresh CODEX_HOME otherwise git-clones the plugin marketplace in the background,
        # and that clone outlives the turn (seen on 0.156.1).
        for tools in (None, '', 'Read'):
            cmd = cx.RUNTIME.build_cmd(prompt='P', tools=tools)
            for f in cx.CODEX_OFF:
                self.assertIn(f'features.{f}=false', cmd)
        self.assertIn('plugins', cx.CODEX_OFF)

    def test_coding_stage_workspace_write(self):
        cmd = cx.RUNTIME.build_cmd(prompt='P', model='gpt-6.2-sol')
        self.assertEqual(cmd[:2], ['codex', 'exec'])
        for flag in ('--strict-config', '--json', '--skip-git-repo-check', '--ephemeral'):
            self.assertIn(flag, cmd)
        self.assertIn('workspace-write', cmd)
        # exec is non-interactive by design — 0.144.5 REJECTS --ask-for-approval
        # (spike finding); the sandbox is the enforcement, never prompts.
        self.assertNotIn('--ask-for-approval', cmd)
        # Security keys pinned per call — -c outranks repo .codex/config.toml.
        self.assertIn('tools.web_search=false', cmd)
        # C1 suppressor (live-verified): a hostile repo's AGENTS.override.md
        # DID steer the model until the instruction budget was capped to zero.
        self.assertIn('project_doc_max_bytes=0', cmd)
        self.assertIn('--ignore-rules', cmd)

    def test_no_tools_stage_read_only_shell_off(self):
        cmd = cx.RUNTIME.build_cmd(prompt='P', tools='')
        self.assertIn('read-only', cmd)
        self.assertIn('features.shell_tool=false', cmd)

    def test_allowlist_maps_to_read_only(self):
        cmd = cx.RUNTIME.build_cmd(prompt='P', tools='Read,Grep,Glob')
        self.assertIn('read-only', cmd)
        self.assertNotIn('features.shell_tool=false', cmd)

    def test_effort_ladder(self):
        cmd = cx.RUNTIME.build_cmd(prompt='P', effort='high')
        self.assertIn('model_reasoning_effort="high"', ' '.join(cmd))
        self.assertNotIn('model_reasoning_effort', ' '.join(cx.RUNTIME.build_cmd(prompt='P')))

    def test_none_is_a_level_unset_is_no_flag(self):
        # 'none' is a real SELECTABLE level on Terra's and Luna's ladders (it means "no
        # reasoning") — distinct from unset effort, which must send no flag at all.
        cmd = cx.RUNTIME.build_cmd(prompt='P', model='gpt-6.1-terra', effort='none')
        self.assertIn('model_reasoning_effort="none"', ' '.join(cmd))
        cmd = cx.RUNTIME.build_cmd(prompt='P', model='gpt-6.1-terra', effort=None)
        self.assertNotIn('model_reasoning_effort', ' '.join(cmd))

    def test_minimal_is_the_old_family_level_and_is_dropped(self):
        # 'minimal' belongs to the 5.4/5.5 family; the live 5.6 API 400s it
        # (unsupported_value, 2026-08-10), so it is off every cataloged codex
        # row's ladder and must degrade to no flag.
        cmd = cx.RUNTIME.build_cmd(prompt='P', model='gpt-6.2-sol', effort='minimal')
        self.assertNotIn('model_reasoning_effort', ' '.join(cmd))


class CatalogLadderContractTest(unittest.TestCase):
    """The catalog promises reasoning_levels are EXACTLY what the runtime flag
    accepts. Enforce it: every level on every codex row must reach the wire —
    a catalog edit that build_cmd would silently drop goes red here (FB-19)."""

    def test_every_catalog_codex_level_reaches_the_flag(self):
        rows = [m for m in cx._catalog.MODEL_CATALOG if m.get('dialect') == 'codex']
        self.assertTrue(rows, 'no codex rows in the catalog')
        for row in rows:
            levels = row.get('reasoning_levels') or []
            self.assertTrue(levels, f'codex row {row["id"]} declares no ladder')
            for level in levels:
                cmd = cx.RUNTIME.build_cmd(prompt='P', model=row['id'], effort=level)
                self.assertIn(
                    f'model_reasoning_effort="{level}"',
                    ' '.join(cmd),
                    f'{row["id"]}: catalog level {level!r} dropped by build_cmd',
                )

    def test_narrower_row_gates_on_its_own_ladder_not_the_union(self):
        """Control-plane/runner catalog skew guard: under a future NARROWER
        ladder, an effort on another codex row's ladder but off THIS row's must
        be dropped — the union is only the fallback for uncataloged ids."""
        row = {'id': 'gpt-narrow', 'dialect': 'codex', 'reasoning_levels': ['low']}
        with (
            mock.patch.dict(cx._catalog._BY_ID, {'gpt-narrow': row}),
            mock.patch.object(
                cx._catalog, 'MODEL_IDS', frozenset(cx._catalog.MODEL_IDS | {'gpt-narrow'})
            ),
        ):
            # 'high' lives on other codex rows' ladders, not this one's: dropped.
            cmd = cx.RUNTIME.build_cmd(prompt='P', model='gpt-narrow', effort='high')
            self.assertNotIn('model_reasoning_effort', ' '.join(cmd))
            # The row's own level still reaches the wire.
            cmd = cx.RUNTIME.build_cmd(prompt='P', model='gpt-narrow', effort='low')
            self.assertIn('model_reasoning_effort="low"', ' '.join(cmd))
            # Uncataloged ids keep the union fallback.
            cmd = cx.RUNTIME.build_cmd(prompt='P', model='not-in-catalog', effort='high')
            self.assertIn('model_reasoning_effort="high"', ' '.join(cmd))

    def test_unknown_effort_still_degrades_silently(self):
        # The silent-degrade contract: a stale control-plane value means no
        # flag, never a crash (main.py _harness_to_config).
        for effort in ('turbo', None):
            cmd = cx.RUNTIME.build_cmd(prompt='P', effort=effort)
            self.assertNotIn('model_reasoning_effort', ' '.join(cmd), effort)


class ParsingTest(unittest.TestCase):
    def test_usage_and_turns_from_turn_completed(self):
        parsed = cx.extract_codex_usage([TURN_DONE, MSG, TURN_DONE])
        self.assertEqual(parsed['turns'], 2)
        self.assertEqual(parsed['usage']['input_tokens'], 49526)
        self.assertEqual(parsed['usage']['cache_read'], 48896)

    def test_failed_turn_captured(self):
        parsed = cx.extract_codex_usage([TURN_FAILED])
        self.assertIn('401', parsed['failed_message'])

    def test_text_from_agent_message_items(self):
        self.assertEqual(cx.extract_codex_text([TURN_DONE, MSG]), 'all done')


class CostDerivationTest(unittest.TestCase):
    def test_unpriced_row_means_none(self):
        # Anthropic rows carry no pricing (the Claude CLI reports its own cost),
        # so deriving must yield None — never a fabricated $0.
        self.assertIsNone(
            cx.derive_cost_usd('claude-opus-5-5', {'input_tokens': 1000, 'output_tokens': 10})
        )
        self.assertIsNone(cx.derive_cost_usd('not-in-the-catalog', {'input_tokens': 5}))

    def test_catalog_priced_gpt_row_derives_a_real_cost(self):
        # gpt-6.2-sol is priced ($2/$10 per MTok) precisely BECAUSE codex reports
        # no cost. 1M in + 100k out = 2.00 + 1.00.
        cost = cx.derive_cost_usd(
            'gpt-6.2-sol',
            {
                'input_tokens': 1_000_000,
                'output_tokens': 100_000,
                'cache_read': 0,
                'cache_write': 0,
            },
        )
        self.assertAlmostEqual(cost, 3.0, places=4)

    def test_cached_input_is_billed_once_not_twice(self):
        """codex reports cached_input_tokens as a SUBSET of input_tokens. Billing
        the full input AND the cache read over-reports several-fold on a warm
        turn — measured 3.3x on this repo's own recorded numbers."""
        # The real numbers from the 2026-08-05 spike: 11873 in, 8960 cached, at that
        # day's rates ($5 in, $0.50 cached), pinned so a price change cannot move it.
        rates = {'input': 5.0, 'output': 30.0, 'cache_read': 0.5, 'cache_write': 0.0}
        with mock.patch.object(cx._catalog, 'pricing', return_value=rates):
            cost = cx.derive_cost_usd(
                'gpt-6.2-sol',
                {'input_tokens': 11873, 'output_tokens': 0, 'cache_read': 8960, 'cache_write': 0},
            )
        expected = (11873 - 8960) * 5.0 / 1e6 + 8960 * 0.5 / 1e6
        self.assertAlmostEqual(cost, round(expected, 6), places=6)
        # And the naive double-count would have been ~3.3x larger.
        naive = 11873 * 5.0 / 1e6 + 8960 * 0.5 / 1e6
        self.assertLess(cost, naive / 3)

    def test_cache_read_larger_than_input_cannot_go_negative(self):
        cost = cx.derive_cost_usd(
            'gpt-6.2-sol',
            {'input_tokens': 100, 'output_tokens': 0, 'cache_read': 500, 'cache_write': 0},
        )
        self.assertGreater(cost, 0)

    def test_priced_row_derives(self):
        with mock.patch.object(
            cx._catalog, 'pricing', return_value={'input': 5.0, 'output': 30.0, 'cache_read': 0.5}
        ):
            cost = cx.derive_cost_usd(
                'gpt-x',
                {
                    'input_tokens': 1_000_000,
                    'output_tokens': 100_000,
                    'cache_read': 0,
                    'cache_write': 0,
                },
            )
        self.assertAlmostEqual(cost, 5.0 + 3.0)

    def test_empty_usage_is_none(self):
        self.assertIsNone(cx.derive_cost_usd('anything', {}))


class ClassifyTest(unittest.TestCase):
    def test_auth_like_patterns_terminal(self):
        for text in (
            '401 unauthorized',
            'Not logged in — run codex login',
            'insufficient quota',
            'invalid api key provided',
        ):
            kind, _ = cx.classify_codex_failure(text)
            self.assertEqual(kind, 'auth', text)

    def test_unknown_failure_is_infra(self):
        kind, msg = cx.classify_codex_failure('connection reset by peer')
        self.assertEqual(kind, 'infra')
        self.assertIn('connection reset', msg)


class RunTest(unittest.TestCase):
    def _run(self, stdout, returncode=0, **kwargs):
        done = subprocess.CompletedProcess(['codex'], returncode, stdout=stdout, stderr='')
        with (
            mock.patch.object(cx.shutil, 'which', return_value='/bin/codex'),
            mock.patch.object(cx.subprocess, 'run', return_value=done) as m,
        ):
            res = cx.RUNTIME.run(prompt='P', model='gpt-6.2-sol', stream=False, **kwargs)
        return res, m

    def test_happy_path(self):
        res, _ = self._run(TURN_DONE + MSG)
        self.assertEqual(res.status, 'ok')
        self.assertEqual(res.turns, 1)
        self.assertEqual(res.usage['output_tokens'], 122)
        # gpt-6.2-sol is priced in the catalog, so the seam DERIVES a cost from
        # the token counts codex reported (codex itself reports none).
        self.assertIsNotNone(res.cost_usd)
        self.assertGreater(res.cost_usd, 0)

    def test_unpriced_model_reports_no_cost_rather_than_zero(self):
        done = subprocess.CompletedProcess(['codex'], 0, stdout=TURN_DONE + MSG, stderr='')
        with (
            mock.patch.object(cx.shutil, 'which', return_value='/bin/codex'),
            mock.patch.object(cx.subprocess, 'run', return_value=done),
        ):
            res = cx.RUNTIME.run(prompt='P', model='some-unpriced-model', stream=False)
        self.assertIsNone(res.cost_usd)

    def test_turn_failed_classifies_even_on_exit_zero(self):
        # codex can exit 0 while the turn failed — the event is authoritative.
        res, _ = self._run(TURN_FAILED, returncode=0)
        self.assertEqual(res.status, 'error')
        self.assertEqual(res.error_kind, 'auth')

    def test_missing_binary_clean_oserror(self):
        with mock.patch.object(cx.shutil, 'which', return_value=None):
            with self.assertRaises(OSError) as ctx:
                cx.RUNTIME.run(prompt='P')
        self.assertIn('unavailable', str(ctx.exception))

    def test_system_prompt_prepended(self):
        _, m = self._run(MSG, system_prompt_append='YOU ARE BUGHUNTER')
        argv = m.call_args.args[0]
        self.assertTrue(argv[-1].startswith('YOU ARE BUGHUNTER\n\nP'))


if __name__ == '__main__':
    unittest.main()
