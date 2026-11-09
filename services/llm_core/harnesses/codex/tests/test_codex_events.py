"""The codex event decoder, tested against RECORDED REAL OUTPUT.

The fixtures in tests/fixtures/codex/ are verbatim stdout from codex-cli 0.144.5 on a
ChatGPT subscription — not hand-written. That matters: every defect this decoder can
have is a defect about what the CLI actually emits, and a fixture I invented would
agree with my assumptions instead of with the binary. When the pinned CLI version is
bumped, re-record these two files; if the decoder still passes, the bump is safe.
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE)))))
from llm_core import codex_events  # noqa: E402

FIX = os.path.join(HERE, 'fixtures')


def decode(name):
    s = codex_events.CodexStream()
    with open(os.path.join(FIX, name), encoding='utf-8') as f:
        for line in f:
            s.feed(line)
    return s


class AgenticTurnTest(unittest.TestCase):
    """A real multi-step run: preamble, shell, patch, verify, answer."""

    def setUp(self):
        self.s = decode('agentic_turn.jsonl')

    def test_both_messages_are_captured_in_order(self):
        self.assertEqual(len(self.s.messages), 2)
        self.assertIn('upper.txt', self.s.messages[-1])

    def test_turn_text_keeps_every_message(self):
        """run_turn shows the model's whole narration, like the Claude path."""
        self.assertIn(self.s.messages[0], self.s.turn_text())
        self.assertIn(self.s.messages[1], self.s.turn_text())

    def test_completion_text_returns_only_the_LAST_message(self):
        """THE preamble trap. This fixture's first message is conversational
        narration; welding it in front of the answer breaks every json.loads
        downstream on a run that actually succeeded."""
        self.assertEqual(self.s.completion_text(), self.s.messages[-1])
        self.assertNotIn('I’ll inspect', self.s.completion_text())

    def test_activity_becomes_renderable_statuses(self):
        names = [n for n, _ in self.s.statuses]
        self.assertIn('run_command', names)
        self.assertIn('apply_patch', names)

    def test_every_status_payload_is_a_dict(self):
        """chat._tool_status_text does .get() on this; a string raises mid-turn."""
        for name, payload in self.s.statuses:
            self.assertIsInstance(payload, dict, f'{name} payload was {type(payload)}')

    def test_statuses_carry_the_detail_the_ui_renders(self):
        cmds = [p.get('command') for n, p in self.s.statuses if n == 'run_command']
        self.assertTrue(any(c for c in cmds), 'no command text on any run_command status')

    def test_reasoning_tokens_are_billed_as_output(self):
        """OpenAI bills reasoning as output; dropping it under-reports real spend."""
        tin, tout = self.s.tokens()
        self.assertEqual(tin, 57432)
        self.assertEqual(tout, 428 + 8)

    def test_liveness_advances_before_the_final_answer(self):
        """There are no token deltas, so activity is the ONLY liveness signal."""
        s = codex_events.CodexStream()
        seen_before_last = 0
        with open(os.path.join(FIX, 'agentic_turn.jsonl'), encoding='utf-8') as f:
            for line in f:
                if '"turn.completed"' in line:
                    seen_before_last = s.chars
                s.feed(line)
        self.assertGreater(seen_before_last, 0)


class ToolFreeCompletionTest(unittest.TestCase):
    def setUp(self):
        self.s = decode('tool_free_completion.jsonl')

    def test_json_answer_survives_intact(self):
        import json

        self.assertEqual(json.loads(self.s.completion_text()), {'ok': True, 'n': 3})

    def test_no_activity_on_a_tool_free_run(self):
        """Proves the liveness gap is real, not theoretical: a tool-free completion
        emits nothing between turn.started and the final message."""
        self.assertEqual(self.s.statuses, [])

    def test_zero_reasoning_is_not_confused_with_missing(self):
        tin, tout = self.s.tokens()
        self.assertEqual((tin, tout), (13700, 13))


class RobustnessTest(unittest.TestCase):
    def test_the_discriminator_is_item_type_not_item_type_underscore(self):
        """`item_type` does not exist in the wire format and reads as None. A parser
        keying on it sees zero messages and reports an empty answer — which looks
        exactly like the model saying nothing."""
        s = codex_events.CodexStream()
        s.feed('{"type":"item.completed","item":{"type":"agent_message","text":"hi"}}')
        self.assertEqual(s.messages, ['hi'])
        s2 = codex_events.CodexStream()
        s2.feed('{"type":"item.completed","item":{"item_type":"agent_message","text":"hi"}}')
        self.assertEqual(s2.messages, [])

    def test_human_readable_noise_on_stdout_is_ignored(self):
        """codex writes plain notices alongside the JSONL; one must never abort a
        paid run."""
        s = codex_events.CodexStream()
        for junk in ('Reading prompt from stdin...', '', 'not json {', '{"broken":'):
            self.assertEqual(s.feed(junk), [])

    def test_turn_failed_is_surfaced_with_its_message(self):
        s = codex_events.CodexStream()
        out = s.feed('{"type":"turn.failed","error":{"message":"not logged in"}}')
        self.assertEqual(out, [('failed', 'not logged in')])
        self.assertEqual(s.failure, 'not logged in')

    def test_turn_failed_without_a_message_still_reports_failure(self):
        s = codex_events.CodexStream()
        s.feed('{"type":"turn.failed"}')
        self.assertTrue(s.failure)

    def test_absent_usage_reports_none_rather_than_a_fake_zero(self):
        s = codex_events.CodexStream()
        s.feed('{"type":"turn.completed"}')
        self.assertEqual(s.tokens(), (None, None))
        self.assertIsNone(s.cached_input())


class UsageAccountingTest(unittest.TestCase):
    """Tokens must not over- or under-bill: usage ACCUMULATES across
    turn.completed events (the runner-side adapter sums; last-wins here silently
    dropped earlier turns), and cached_input_tokens — a SUBSET of input billed at
    ~1/10 rate — is surfaced separately for the pricing seam."""

    def test_multiple_turn_completed_events_sum_not_overwrite(self):
        s = codex_events.CodexStream()
        s.feed(
            '{"type":"turn.completed","usage":{"input_tokens":100,'
            '"cached_input_tokens":60,"output_tokens":10,'
            '"reasoning_output_tokens":5}}'
        )
        s.feed(
            '{"type":"turn.completed","usage":{"input_tokens":40,'
            '"cached_input_tokens":30,"output_tokens":2,'
            '"reasoning_output_tokens":0}}'
        )
        self.assertEqual(s.tokens(), (140, 12 + 5))
        self.assertEqual(s.cached_input(), 90)

    def test_single_event_case_matches_the_recorded_fixture(self):
        """Behavior-identical to last-wins for the shape every recorded real
        stream actually has (exactly one turn.completed)."""
        s = decode('agentic_turn.jsonl')
        self.assertEqual(s.tokens(), (57432, 428 + 8))
        self.assertEqual(s.cached_input(), 47104)

    def test_cached_absent_reports_none_not_zero(self):
        s = codex_events.CodexStream()
        s.feed('{"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":1}}')
        self.assertEqual(s.tokens(), (5, 1))
        self.assertIsNone(s.cached_input())


class ClassifyCommandTest(unittest.TestCase):
    """classify_command: the run_command sub-classifier the local usage report
    depends on to tell Codex exploration from Codex mutation (codex has no
    separate read tool — both go through run_command)."""

    def test_read_shaped_commands_classify_as_read(self):
        for cmd in (
            'cat foo.py',
            'grep -rn TODO .',
            'ls -la src/',
            'find . -name "*.py"',
            'rg TODO',
            'head -n 20 foo.py',
            'wc -l foo.py',
        ):
            self.assertEqual(codex_events.classify_command(cmd), 'run_command:read', cmd)

    def test_write_shaped_commands_classify_as_write(self):
        for cmd in (
            'rm -rf build',
            'sed -i s/x/y/ foo.py',
            'npm install',
            'git commit -m x',
            'python setup.py install',
            'echo hi > foo.py',
        ):
            self.assertEqual(codex_events.classify_command(cmd), 'run_command:write', cmd)

    def test_absolute_path_binary_classifies_on_basename(self):
        self.assertEqual(codex_events.classify_command('/bin/cat foo.py'), 'run_command:read')

    def test_empty_or_missing_command_defaults_to_write(self):
        self.assertEqual(codex_events.classify_command(''), 'run_command:write')
        self.assertEqual(codex_events.classify_command(None), 'run_command:write')

    def test_pipe_classifies_on_the_first_command(self):
        # A false-negative case (rm half is missed) is a documented accuracy
        # caveat, not a bug — the classifier is first-token-only by design.
        self.assertEqual(codex_events.classify_command('cat foo.py | grep bar'), 'run_command:read')

    def test_real_shell_wrapped_command_unwraps_correctly(self):
        # codex-cli NEVER execs the model's command directly — every real
        # command_execution is shaped '/bin/zsh -lc "<script>"' (see
        # tests/fixtures/codex/agentic_turn.jsonl). Without unwrapping, EVERY
        # call's first token is 'zsh' and everything misclassifies as write.
        wrapped_read = (
            "/bin/zsh -lc \"pwd && rg --files -g 'words.txt' "
            "-g 'AGENTS.md' && wc -l words.txt && "
            "sed -n '1,120p' words.txt\""
        )
        self.assertEqual(codex_events.classify_command(wrapped_read), 'run_command:read')
        wrapped_write = '/bin/zsh -lc "rm -rf build && npm install"'
        self.assertEqual(codex_events.classify_command(wrapped_write), 'run_command:write')

    def test_fixture_commands_all_classify_as_read(self):
        # The recorded agentic_turn.jsonl fixture is a pure exploration turn
        # (pwd/rg/wc/sed reading two files, then apply_patch does the one real
        # write) — every command_execution in it must classify as read.
        HERE = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(HERE, 'fixtures', 'agentic_turn.jsonl')
        s = codex_events.CodexStream()
        with open(path, encoding='utf-8') as f:
            for line in f:
                s.feed(line)
        commands = [payload['command'] for name, payload in s.statuses if name == 'run_command']
        self.assertTrue(commands)
        for cmd in commands:
            self.assertEqual(codex_events.classify_command(cmd), 'run_command:read', cmd)


if __name__ == '__main__':
    unittest.main()


class SourcesProxyCallsRenderAsCatalogStepsTest(unittest.TestCase):
    """Phase 2b: a call to varic's own stdio proxy is an `mcp_tool_call` like any other, and
    it has to reach the chat layer under the BARE catalog name — that is what makes a sourced
    codex turn read "Asking logs..." instead of naming a socket."""

    def _status(self, tool):
        s = codex_events.CodexStream()
        return s.feed(
            '{"type":"item.started","item":{"type":"mcp_tool_call","tool":"' + tool + '",'
            '"arguments":{"source":"logs","tool":"search","args":{}}}}'
        )

    def test_the_proxys_own_spelling_arrives_as_the_catalog_name(self):
        ((kind, (name, payload)),) = self._status('orch_sources__source_call')
        self.assertEqual(kind, 'status')
        self.assertEqual(name, 'source_call')
        self.assertEqual(payload['source'], 'logs')

    def test_another_servers_tool_keeps_its_own_name(self):
        ((_, (name, _payload)),) = self._status('sentry__issues')
        self.assertEqual(name, 'sentry__issues')
