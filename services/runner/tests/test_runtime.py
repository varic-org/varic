"""Slice 1 (QM_SLICE_1_RUNTIME_SEAM.md): the runtime seam.

Golden-argv tests pin build_cmd to the EXACT flag shapes the 11 inline spawn sites
had before the seam — argv drift here is behaviour drift in disguise. Result-shape
tests pin RuntimeResult's contract (cost 0.0 ⟹ None, classification, usage).
Resolution tests pin qm's router rule: explicit-unknown raises, None inherits.

No network, no real claude. Run: python3 -m unittest runner.tests.test_runtime
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import runtime as rt
    import runtime_claude as rc
except ImportError:
    from runner import runtime as rt
    from runner.runtime import claude as rc


RESULT_EVENT = (
    '{"type":"result","subtype":"success","is_error":false,'
    '"total_cost_usd":0.0421,"num_turns":7,'
    '"usage":{"input_tokens":1200,"output_tokens":340,'
    '"cache_read_input_tokens":9000,"cache_creation_input_tokens":50}}\n'
)
AUTH_ERROR_EVENT = (
    '{"type":"result","is_error":true,"api_error_status":401,"result":"invalid x-api-key"}\n'
)


class ProfileTest(unittest.TestCase):
    def test_profile_is_frozen_and_hashable(self):
        p = rc.PROFILE
        hash(p)  # frozen dataclass ⟹ hashable
        with self.assertRaises(Exception):  # noqa: B017
            p.id = 'other'

    def test_unknown_capability_probe_returns_false(self):
        # Callers may probe freely — an unknown capability is False, never a raise.
        self.assertFalse(rc.PROFILE.can('teleportation'))

    def test_declared_capabilities(self):
        # 'reasoning-effort' restored (FB-19 round 2): the claude CLI has a real
        # per-call `--effort` flag; per-model acceptance lives on catalog rows.
        for cap in ('tool-restriction', 'cost-reporting', 'images', 'reasoning-effort'):
            self.assertTrue(rc.PROFILE.can(cap))


class CapabilityGateTest(unittest.TestCase):
    """E1 — a DECLARATION IS A PROMISE THE DISPATCHER COLLECTS.

    For its whole life `RuntimeProfile.can()` had exactly ONE production consumer
    (`mark_assets`), so a profile could declare `tool-restriction`
    for weeks while its adapter implemented none, and the only symptom was the sherlock
    pre-map and the 900s rulebook scan — both documented read-only — holding write, edit
    and bash on the customer's own checkout. Nothing failed. Nothing logged. That is B2,
    and its root cause was that a declaration nobody asks is a comment.

    These tests pin the ASKING, not the answer: all three runtimes declare and implement
    tool-restriction today, so the gate is a tripwire. It has to be provably armed."""

    def _profile(self, *caps):
        return rt.RuntimeProfile(
            id='fake', control_transport='cli-stream-json', capabilities=frozenset(caps)
        )

    def test_a_declared_capability_passes_silently(self):
        rt.require_capability(self._profile('tool-restriction'), 'tool-restriction', request='x')

    def test_an_undeclared_capability_raises_naming_everything_a_reader_needs(self):
        """The message is the deliverable. A bare assertion here would say
        "AssertionError" to someone staring at a stage that silently changed behaviour."""
        with self.assertRaises(rt.RuntimeCapabilityMissing) as caught:
            rt.require_capability(
                self._profile('cost-reporting'),
                'tool-restriction',
                request="the tools='' restriction",
            )
        message = str(caught.exception)
        self.assertIn("'fake'", message)  # which runtime
        self.assertIn('tool-restriction', message)  # which capability
        self.assertIn("tools=''", message)  # what was being attempted
        self.assertIn('cost-reporting', message)  # what it DOES declare

    def test_the_refusal_is_not_a_generic_error(self):
        """A caller that means to handle "this dialect cannot do that" must be able to,
        without catching every RuntimeError in the process."""
        self.assertTrue(issubclass(rt.RuntimeCapabilityMissing, RuntimeError))

    def test_every_shipped_runtime_declares_tool_restriction_today(self):
        """The gate is only a tripwire while this holds. If a future adapter cannot
        restrict tools, the honest move is to declare nothing and let the read-only
        stages refuse on it — NOT to declare the capability so this test stays green.

        The three profiles are imported BY NAME rather than read off the registry:
        registration is an import side effect of `runner.main`, so a registry walk here
        would cover one runtime when this module runs alone and three when another test
        happened to import main first. An order-dependent assertion that silently
        shrinks to nothing is the failure this whole batch exists to delete."""
        try:  # the runner is imported both flat and as a package — see the header
            import runtime_codex as codex  # noqa: PLC0415
            import runtime_pi as pi  # noqa: PLC0415
        except ImportError:
            from runner.runtime import codex as codex  # noqa: PLC0415
            from runner.runtime import pi as pi  # noqa: PLC0415

        for profile in (rc.PROFILE, codex.PROFILE, pi.PROFILE, pi.HOSTED_PROFILE):
            self.assertTrue(
                profile.can('tool-restriction'),
                f'{profile.id} no longer restricts tools — read-only stages must be '
                f'refused on it, and run_model will now raise rather than run them '
                f'unrestricted. That refusal is correct; update this test deliberately.',
            )


class ResolutionTest(unittest.TestCase):
    def test_none_inherits_the_default(self):
        self.assertIs(rt.get_runtime(None), rc.RUNTIME)
        self.assertIs(rt.get_runtime(), rc.RUNTIME)

    def test_explicit_claude_resolves(self):
        self.assertIs(rt.get_runtime('claude'), rc.RUNTIME)

    def test_explicit_unknown_raises(self):
        # qm harness-router rule: an explicit request that can't be honoured must
        # fail loudly, never silently downgrade.
        with self.assertRaises(KeyError):
            rt.get_runtime('gemini')


class BuildCmdGoldenTest(unittest.TestCase):
    """Each case is one pre-seam spawn site's argv, byte-for-byte."""

    def test_worker_default(self):
        self.assertEqual(
            rc.RUNTIME.build_cmd(prompt='P', model='M'),
            [
                'claude',
                '-p',
                'P',
                '--model',
                'M',
                '--output-format',
                'stream-json',
                '--verbose',
                '--dangerously-skip-permissions',
            ],
        )

    def test_fast_path_bare_no_tools(self):
        self.assertEqual(
            rc.RUNTIME.build_cmd(prompt='P', model='M', ambient_flag='--bare', tools=''),
            [
                'claude',
                '-p',
                'P',
                '--model',
                'M',
                '--bare',
                '--tools',
                '',
                '--output-format',
                'stream-json',
                '--verbose',
                '--dangerously-skip-permissions',
            ],
        )

    def test_readonly_tools_allowlist(self):
        self.assertEqual(
            rc.RUNTIME.build_cmd(prompt='P', model='M', tools='Read,Grep,Glob'),
            [
                'claude',
                '-p',
                'P',
                '--model',
                'M',
                '--tools',
                'Read,Grep,Glob',
                '--output-format',
                'stream-json',
                '--verbose',
                '--dangerously-skip-permissions',
            ],
        )

    def test_stdin_conflict_resolver_shape(self):
        # Prompt on stdin, CLI-default output, NO skip-permissions — the one site
        # that never had it.
        self.assertEqual(
            rc.RUNTIME.build_cmd(model='M', output=None, skip_permissions=False),
            ['claude', '-p', '--model', 'M'],
        )

    def test_text_output_distill_shape(self):
        self.assertEqual(
            rc.RUNTIME.build_cmd(prompt='P', model='M', output='text'),
            [
                'claude',
                '-p',
                'P',
                '--model',
                'M',
                '--output-format',
                'text',
                '--dangerously-skip-permissions',
            ],
        )

    def test_bare_worker_with_appended_system_prompt(self):
        cmd = rc.RUNTIME.build_cmd(
            prompt='P', model='M', ambient_flag='--safe-mode', system_prompt_append='BRIEF'
        )
        self.assertIn('--safe-mode', cmd)
        self.assertEqual(cmd[-2:], ['--append-system-prompt', 'BRIEF'])


class CatalogLadderContractTest(unittest.TestCase):
    """The catalog promises reasoning_levels are EXACTLY what the runtime flag
    accepts. Enforce it: every level on every claude row with a ladder must
    reach the wire as `--effort <level>` — a catalog edit that build_cmd would
    silently drop goes red here (FB-19 round 2: claude --effort is real;
    mirror of test_runtime_codex.CatalogLadderContractTest)."""

    def test_every_catalog_claude_level_reaches_the_flag(self):
        rows = [
            m
            for m in rc._catalog.MODEL_CATALOG
            if m.get('dialect') == 'claude' and m.get('reasoning_levels')
        ]
        self.assertTrue(rows, 'no claude rows with a ladder in the catalog')
        for row in rows:
            for level in row['reasoning_levels']:
                cmd = rc.RUNTIME.build_cmd(prompt='P', model=row['id'], effort=level)
                self.assertIn(
                    f'--effort {level}',
                    ' '.join(cmd),
                    f'{row["id"]}: catalog level {level!r} dropped by build_cmd',
                )

    def test_ladderless_claude_row_drops_every_effort(self):
        # A row with NO ladder (the API rejects effort for it; Haiku 4.5 was one) —
        # an effort must never reach its wire, whatever other rows accept. The current
        # catalog has none, so the row is planted.
        row = {'id': 'claude-ladderless', 'dialect': 'claude'}
        with (
            mock.patch.dict(rc._catalog._BY_ID, {'claude-ladderless': row}),
            mock.patch.object(
                rc._catalog, 'MODEL_IDS', frozenset(rc._catalog.MODEL_IDS | {'claude-ladderless'})
            ),
        ):
            cmd = rc.RUNTIME.build_cmd(prompt='P', model='claude-ladderless', effort='high')
        self.assertNotIn('--effort', ' '.join(cmd), "effort reached a ladderless model's wire")

    def test_narrower_row_gates_on_its_own_ladder_not_the_union(self):
        """Control-plane/runner catalog skew guard: an effort on another claude
        row's ladder but off THIS row's must be dropped — the union is only the
        fallback for uncataloged ids."""
        row = {'id': 'claude-narrow', 'dialect': 'claude', 'reasoning_levels': ['low']}
        with (
            mock.patch.dict(rc._catalog._BY_ID, {'claude-narrow': row}),
            mock.patch.object(
                rc._catalog, 'MODEL_IDS', frozenset(rc._catalog.MODEL_IDS | {'claude-narrow'})
            ),
        ):
            # 'max' lives on other claude rows' ladders, not this one's: dropped.
            cmd = rc.RUNTIME.build_cmd(prompt='P', model='claude-narrow', effort='max')
            self.assertNotIn('--effort', ' '.join(cmd))
            # The row's own level still reaches the wire.
            cmd = rc.RUNTIME.build_cmd(prompt='P', model='claude-narrow', effort='low')
            self.assertIn('--effort low', ' '.join(cmd))
            # Uncataloged ids keep the union fallback.
            cmd = rc.RUNTIME.build_cmd(prompt='P', model='claude-not-cataloged', effort='max')
            self.assertIn('--effort max', ' '.join(cmd))

    def test_unknown_effort_still_degrades_silently(self):
        # The silent-degrade contract: a stale control-plane value means no
        # flag, never a crash (main.py _harness_to_config).
        for effort in ('turbo', None):
            cmd = rc.RUNTIME.build_cmd(prompt='P', model='claude-opus-5-5', effort=effort)
            self.assertNotIn('--effort', ' '.join(cmd), str(effort))


class RunCaptureTest(unittest.TestCase):
    def _capture(self, stdout, returncode=0, **kwargs):
        completed = subprocess.CompletedProcess(['claude'], returncode, stdout=stdout, stderr='')
        with mock.patch.object(rc.subprocess, 'run', return_value=completed) as m:
            res = rc.RUNTIME.run(prompt='P', model='M', stream=False, **kwargs)
        return res, m

    def test_metrics_parsed_from_result_event(self):
        res, _ = self._capture('noise\n' + RESULT_EVENT)
        self.assertEqual(res.cost_usd, 0.0421)
        self.assertEqual(res.turns, 7)
        self.assertEqual(res.usage['input_tokens'], 1200)
        self.assertEqual(res.usage['cache_read'], 9000)
        self.assertEqual(res.status, 'ok')
        self.assertEqual((res.error_kind, res.error_message), ('', ''))

    def test_unreported_cost_is_none_not_zero(self):
        # Subscription runs report total_cost_usd:0 (or omit it) — the seam spells
        # "not reported" as None so downstream never renders a fake $0.00.
        res, _ = self._capture('{"type":"result","is_error":false,"num_turns":2}\n')
        self.assertIsNone(res.cost_usd)
        self.assertEqual(res.turns, 2)

    def test_auth_error_classified_infra(self):
        res, _ = self._capture(AUTH_ERROR_EVENT, returncode=1)
        self.assertEqual(res.status, 'error')
        self.assertEqual(res.error_kind, 'infra')
        self.assertIn('rejected the API key', res.error_message)

    def test_nonzero_exit_without_result_event_is_error_status(self):
        res, _ = self._capture('garbage\n', returncode=3)
        self.assertEqual(res.status, 'error')
        self.assertEqual(res.exit_code, 3)
        self.assertEqual(res.error_kind, '')  # classification stays event-driven

    def test_stdin_input_forwarded(self):
        _, m = self._capture('out', stdin_input='THE PROMPT', output=None, skip_permissions=False)
        self.assertEqual(m.call_args.kwargs.get('input'), 'THE PROMPT')

    def test_text_round_trips_lines(self):
        res, _ = self._capture('a\nb\n')
        self.assertEqual(res.lines, ['a\n', 'b\n'])
        self.assertEqual(res.text, 'a\nb\n')


class _FakeStdout:
    def __init__(self, lines):
        self._lines = list(lines)

    def readline(self):
        return self._lines.pop(0) if self._lines else ''


class RunStreamTest(unittest.TestCase):
    def _proc(self, lines, returncode=0):
        proc = mock.Mock()
        proc.stdout = _FakeStdout(lines)
        proc.returncode = returncode
        proc.wait = mock.Mock(return_value=returncode)
        return proc

    def test_stream_collects_and_echoes_and_waits_with_timeout(self):
        proc = self._proc(['x\n', RESULT_EVENT])
        with (
            mock.patch.object(rc.subprocess, 'Popen', return_value=proc),
            mock.patch('builtins.print') as echo,
        ):
            res = rc.RUNTIME.run(prompt='P', model='M', timeout=180)
        self.assertEqual(res.lines, ['x\n', RESULT_EVENT])
        self.assertEqual(res.cost_usd, 0.0421)
        proc.wait.assert_called_once_with(timeout=180)
        # Echo-to-journal behaviour preserved: every line printed unbuffered.
        echo.assert_any_call('x\n', end='', flush=True)

    def test_wait_timeout_kills_child_and_reraises(self):
        proc = self._proc(['x\n'])
        proc.wait = mock.Mock(side_effect=subprocess.TimeoutExpired('claude', 180))
        with mock.patch.object(rc.subprocess, 'Popen', return_value=proc):
            with self.assertRaises(subprocess.TimeoutExpired):
                rc.RUNTIME.run(prompt='P', model='M', timeout=180)
        proc.kill.assert_called_once()

    def test_spawn_oserror_propagates(self):
        with mock.patch.object(rc.subprocess, 'Popen', side_effect=OSError('no claude')):
            with self.assertRaises(OSError):
                rc.RUNTIME.run(prompt='P', model='M')


class MainAliasTest(unittest.TestCase):
    def test_main_reexports_the_moved_parsers(self):
        try:
            import main as rm
        except ImportError:
            from runner import main as rm
        self.assertIs(rm._extract_run_metrics, rc.extract_run_metrics)
        self.assertIs(rm._classify_result_event, rc.classify_result_event)


if __name__ == '__main__':
    unittest.main()
