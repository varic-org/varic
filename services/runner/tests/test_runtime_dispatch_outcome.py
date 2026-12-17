"""Reading a run's OUTCOME must match the runtime that produced it.

Split out of `test_runtime_dispatch.py` (930 lines, over the ceiling). Dispatch is only
half the seam: the marker parser and the metrics parser are per-runtime too, and a Claude
parser pointed at codex output reports "no changes produced" and a fabricated $0.00 for a
correct implementation. Plus the commit-on-behalf rule, which is the same failure one
layer down — a runtime that cannot write `.git` still did the work.

No network, no real CLI. Run:
    cd services && python3 -m unittest runner.tests.test_runtime_dispatch_outcome
"""

import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import main  # noqa: E402


class WorkerResultPerRuntimeTest(unittest.TestCase):
    """Reading a run's OUTCOME must match the runtime that produced it.

    Every one of these was found by running a real ticket through codex on a real
    repo — the unit suite and the e2e dispatch were both green while the pipeline
    reported "no changes produced" for a correct implementation."""

    CODEX_MARKER = json.dumps(
        {
            'type': 'item.completed',
            'item': {
                'type': 'agent_message',
                'text': '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":["src/App.jsx"],'
                '"notes":"done"}\n<<<END>>>',
            },
        }
    )

    def test_marker_is_found_when_json_escaped(self):
        """codex nests the marker in a JSONL event, so its braces and newlines are
        backslash-escaped and the plain regex cannot see it."""
        self.assertEqual(
            main._extract_marker_json([self.CODEX_MARKER]),
            {'status': 'IMPLEMENTED', 'files': ['src/App.jsx'], 'notes': 'done'},
        )

    def test_marker_still_found_when_plain(self):
        plain = '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":[],"notes":"x"}\n<<<END>>>'
        self.assertEqual(main._extract_marker_json(plain.split('\n'))['status'], 'IMPLEMENTED')

    def test_no_marker_is_still_none(self):
        self.assertIsNone(main._extract_marker_json(['{"type":"turn.completed"}', 'noise']))

    # pi drops its per-token deltas and restates the whole message in `message_end`, the
    # marker JSON-escaped inside its `content` list: the escaped branch must reach it.
    PI_MARKER = [
        json.dumps({'type': 'message_update', 'assistantMessageEvent': {'delta': 'Done.'}}),
        json.dumps(
            {
                'type': 'message_end',
                'message': {
                    'role': 'assistant',
                    'content': [
                        {
                            'type': 'text',
                            'text': 'Done.\n<<<RESULT>>>\n{"status":"IMPLEMENTED",'
                            '"files":["src/App.jsx"],"notes":"done"}\n<<<END>>>',
                        }
                    ],
                },
            }
        ),
    ]

    def test_marker_is_found_in_a_pi_message_end(self):
        """Unparsed, this returns None and the commit-on-behalf guard then treats a
        dirty worktree as "no changes produced" — and RESETS it. Real work destroyed,
        the exact incident the codex branch above was written to stop."""
        self.assertEqual(
            main._extract_marker_json(self.PI_MARKER),
            {'status': 'IMPLEMENTED', 'files': ['src/App.jsx'], 'notes': 'done'},
        )

    def test_codex_metrics_come_from_turn_completed(self):
        """Claude's parser over codex output yields cost 0.0 and null tokens — a
        fabricated $0.00 on a run that really spent money."""
        lines = [
            json.dumps(
                {
                    'type': 'turn.completed',
                    'usage': {
                        'input_tokens': 85950,
                        'cached_input_tokens': 74240,
                        'output_tokens': 1160,
                    },
                }
            )
        ]
        m = main._metrics_for(lines, 'gpt-6.2-sol')
        self.assertEqual(m['input_tokens'], 85950)
        self.assertEqual(m['output_tokens'], 1160)
        self.assertEqual(m['cache_read'], 74240)
        self.assertGreater(m['cost_usd'], 0, 'a priced model must not report zero cost')

    def test_claude_metrics_path_is_untouched(self):
        """Claude's numbers live on its `result` event — the parser keys off that,
        so the fixture has to be the real shape, not a bare object."""
        line = '{"type":"result","subtype":"success","total_cost_usd":0.05,"num_turns":3}'
        m = main._metrics_for([line], 'claude-opus-5-5')
        self.assertEqual(m['cost_usd'], 0.05)
        self.assertEqual(m['turns'], 3)

    def test_unpriced_model_reports_no_cost_rather_than_zero(self):
        lines = [
            json.dumps(
                {'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 2}}
            )
        ]
        self.assertIsNone(main._metrics_for(lines, 'gpt-not-in-catalog-9')['cost_usd'])


class EchoedTemplateTest(unittest.TestCase):
    """The marker is the LAST thing the worker prints — so the LAST one must win.

    The worker prompt hands the model both marker templates VERBATIM ("output EXACTLY
    this block"), and models routinely quote one while narrating what they are about to
    do. `re.search` reads the ECHO. Every wrong answer below lands on the same path:
    `_parse_worker_result` sees a non-IMPLEMENTED payload, refuses to commit the dirty
    worktree, and the retry ladder then runs `_reset_tree` — `git reset --hard` plus
    `git clean -fd` over the agent's finished work. That is the incident this parser
    was written to stop, reached from the other end.

    The templates are read out of the real prompt rather than copied, so a reworded
    prompt moves this suite with it."""

    TEMPLATES = [
        m.group(0)
        for m in re.finditer(
            r'<<<RESULT>>>.*?<<<END>>>',
            main._worker_prompt({'id': 'T-1', 'title': 'do it'}, 'agent'),
            re.DOTALL,
        )
    ]
    ECHO_IMPLEMENTED, ECHO_NOTHING, ECHO_BLOCKED = TEMPLATES

    REAL_IMPLEMENTED = (
        '<<<RESULT>>>\n{"status":"IMPLEMENTED","files":["src/App.jsx"],"notes":"done"}\n<<<END>>>'
    )
    REAL_BLOCKED = '<<<RESULT>>>\n{"status":"BLOCKED","files":[],"notes":"no"}\n<<<END>>>'

    @staticmethod
    def _plain(text):
        """claude: the marker sits in the stream as-is."""
        return text.split('\n')

    @staticmethod
    def _escaped(text):
        """codex: the whole assistant message is one JSONL event's string value."""
        return [
            json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}})
        ]

    def _each_dialect(self, text):
        """`[(dialect, parsed)]` — every runtime shape, from one assistant message.

        Both branches are exercised on every case on purpose: the echo problem is
        the model's, not the transport's, so a fix on one branch and not the others is
        the same bug with a smaller blast radius."""
        return [
            (name, main._extract_marker_json(render(text)))
            for name, render in (
                ('plain', self._plain),
                ('json-escaped', self._escaped),
            )
        ]

    def test_the_templates_are_still_the_three_the_prompt_hands_the_model(self):
        """Guard the guard: if the prompt stops carrying three literal blocks, every
        echo case below silently degrades into a control."""
        self.assertEqual(len(self.TEMPLATES), 3)
        self.assertIn('IMPLEMENTED', self.ECHO_IMPLEMENTED)
        self.assertIn('NOTHING_TO_CHANGE', self.ECHO_NOTHING)
        self.assertIn('BLOCKED', self.ECHO_BLOCKED)

    def test_an_echoed_implemented_template_does_not_eat_the_real_marker(self):
        """The template is not valid JSON (`"files":["path",...]`), so first-match-wins
        parsed it to None — the worker's real IMPLEMENTED claim never seen at all."""
        text = f'I will now do this.\n{self.ECHO_IMPLEMENTED}\nDone.\n{self.REAL_IMPLEMENTED}'
        for dialect, got in self._each_dialect(text):
            with self.subTest(dialect=dialect):
                self.assertEqual(
                    got, {'status': 'IMPLEMENTED', 'files': ['src/App.jsx'], 'notes': 'done'}
                )

    def test_an_echoed_blocked_template_does_not_outrank_the_real_marker(self):
        """The BLOCKED template IS valid JSON, so first-match-wins returned BLOCKED for
        a run that finished — the destructive direction. Same for nothing-to-change."""
        for echo in (self.ECHO_BLOCKED, self.ECHO_NOTHING):
            text = f'Otherwise I would print:\n{echo}\n{self.REAL_IMPLEMENTED}'
            for dialect, got in self._each_dialect(text):
                with self.subTest(dialect=dialect, echo=echo[14:40]):
                    self.assertEqual(got['status'], 'IMPLEMENTED')

    def test_a_retry_in_one_stream_reads_as_its_last_attempt(self):
        """Same session, two attempts: blocked, then it got there. The last marker is
        the answer — reading the first grades a finished ticket BLOCKED."""
        text = f'{self.REAL_BLOCKED}\nActually, trying once more.\n{self.REAL_IMPLEMENTED}'
        for dialect, got in self._each_dialect(text):
            with self.subTest(dialect=dialect):
                self.assertEqual(got['status'], 'IMPLEMENTED')

    def test_a_lone_marker_is_unchanged(self):
        """The control. Last-wins must not move the single-marker answer."""
        for dialect, got in self._each_dialect(f'All done.\n{self.REAL_IMPLEMENTED}'):
            with self.subTest(dialect=dialect):
                self.assertEqual(
                    got, {'status': 'IMPLEMENTED', 'files': ['src/App.jsx'], 'notes': 'done'}
                )

    def test_a_lone_unparseable_template_is_still_none(self):
        """An echo and nothing else is not a claim of success — it must stay None so
        the commit-on-behalf guard refuses, rather than promoting the template."""
        for dialect, got in self._each_dialect(f'I plan to print:\n{self.ECHO_IMPLEMENTED}'):
            with self.subTest(dialect=dialect):
                self.assertIsNone(got)

    def test_the_last_marker_wins_over_a_later_unparseable_one(self):
        """Last that PARSES, not last that matches: a truncated stream whose final block
        is half-written must fall back to the complete claim before it, not to None."""
        text = f'{self.REAL_IMPLEMENTED}\n{self.ECHO_IMPLEMENTED}'
        for dialect, got in self._each_dialect(text):
            with self.subTest(dialect=dialect):
                self.assertEqual(got['status'], 'IMPLEMENTED')


class CommitOnBehalfTest(unittest.TestCase):
    """A runtime that cannot write .git still did the work — git state must reflect it."""

    def setUp(self):
        import subprocess
        import tempfile

        self.sp = subprocess
        self.repo = tempfile.mkdtemp(prefix='commit-behalf-')
        r = lambda *a: subprocess.run(list(a), cwd=self.repo, capture_output=True, check=False)
        r('git', 'init', '-q')
        r('git', 'config', 'user.email', 't@t')
        r('git', 'config', 'user.name', 't')
        with open(os.path.join(self.repo, 'a.txt'), 'w') as f:
            f.write('one\n')
        r('git', 'add', '-A')
        r('git', 'commit', '-qm', 'base')

    def tearDown(self):
        import shutil

        shutil.rmtree(self.repo, ignore_errors=True)

    def _head(self):
        return self.sp.run(
            ['git', '-C', self.repo, 'rev-parse', 'HEAD'], capture_output=True, text=True
        ).stdout.strip()

    BLOCKED_MARKER = json.dumps(
        {
            'type': 'item.completed',
            'item': {
                'type': 'agent_message',
                'text': '<<<RESULT>>>\n{"status":"BLOCKED","notes":"cannot complete: missing schema"}\n<<<END>>>',
            },
        }
    )
    ERROR_EVENT = (
        '{"type":"result","subtype":"error_during_execution",'
        '"is_error":true,"result":"crashed mid-run"}'
    )

    def _dirty(self):
        with open(os.path.join(self.repo, 'a.txt'), 'w') as f:
            f.write('two\n')  # an uncommitted edit on disk

    def test_dirty_tree_is_committed_and_reported_as_implemented(self):
        base = self._head()
        self._dirty()
        res = main._parse_worker_result(
            [WorkerResultPerRuntimeTest.CODEX_MARKER],
            self.repo,
            {'id': 'T-1', 'title': 'do it'},
            base,
        )
        self.assertEqual(res.status, 'IMPLEMENTED')
        self.assertIn('a.txt', res.files)
        self.assertNotEqual(self._head(), base, 'the work should now be committed')

    def test_clean_tree_is_left_alone(self):
        """No dirty tree = nothing to rescue; must not invent an empty commit."""
        base = self._head()
        res = main._parse_worker_result(['no marker'], self.repo, {'id': 'T-2'}, base)
        self.assertEqual(self._head(), base)
        self.assertEqual(res.status, 'BLOCKED')

    def test_blocked_marker_with_dirty_tree_stays_blocked_and_dirty(self):
        """The agent SAID it could not finish — a half-finished edit is not work to
        rescue, it is garbage the retry ladder must reset. Promoting it skipped the
        ladder and flowed partial edits into verify/review/PR as a success."""
        base = self._head()
        self._dirty()
        res = main._parse_worker_result(
            [self.BLOCKED_MARKER], self.repo, {'id': 'T-3', 'title': 'do it'}, base
        )
        self.assertEqual(res.status, 'BLOCKED')
        self.assertEqual(res.files, [])
        self.assertIn('cannot complete: missing schema', res.notes)
        self.assertEqual(self._head(), base, 'a BLOCKED run must not be committed on behalf')
        dirty = self.sp.run(
            ['git', '-C', self.repo, 'status', '--porcelain'], capture_output=True, text=True
        ).stdout.strip()
        self.assertTrue(dirty, 'the tree must stay dirty so _reset_tree/retry semantics hold')

    def test_crashed_run_with_dirty_tree_is_not_promoted(self):
        """A CLI crash mid-edit (is_error result event, no marker) must classify as
        infra — not have its half-finished edit committed and counted as done."""
        base = self._head()
        self._dirty()
        res = main._parse_worker_result([self.ERROR_EVENT], self.repo, {'id': 'T-4'}, base)
        self.assertEqual(res.status, 'BLOCKED')
        self.assertEqual(
            res.error_kind,
            'infra',
            'error classification must run — it was skipped when the '
            'on-behalf commit made `changed` non-empty',
        )
        self.assertEqual(self._head(), base)

    def test_pi_marker_rescues_the_dirty_tree(self):
        """The destructive half of the same bug. With the marker unparsed the
        guard sees status=None, skips commit-on-behalf, and reports BLOCKED with "no
        changes produced" — after which the retry ladder resets the tree and the
        agent's real work is gone."""
        base = self._head()
        self._dirty()
        res = main._parse_worker_result(
            WorkerResultPerRuntimeTest.PI_MARKER,
            self.repo,
            {'id': 'T-6', 'title': 'do it', '_model': 'gemini-4-hydrogen'},
            base,
        )
        self.assertEqual(res.status, 'IMPLEMENTED')
        self.assertIn('a.txt', res.files)
        self.assertNotEqual(self._head(), base, 'the work should now be committed')

    def test_implemented_marker_with_infra_error_is_not_committed(self):
        """The infra half of the gate, independently: even when the marker claims
        IMPLEMENTED, a stream that shows the CLI failed must not get its dirty
        tree committed on the agent's behalf."""
        base = self._head()
        self._dirty()
        res = main._parse_worker_result(
            [WorkerResultPerRuntimeTest.CODEX_MARKER, self.ERROR_EVENT],
            self.repo,
            {'id': 'T-5'},
            base,
        )
        self.assertEqual((res.status, res.error_kind), ('BLOCKED', 'infra'))
        self.assertEqual(res.files, [])
        self.assertEqual(self._head(), base)


if __name__ == '__main__':
    unittest.main()
