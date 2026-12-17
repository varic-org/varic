"""D1 LAYER 2: the worker path — a 401 answered AS THE WORK, and the tool_use guard.

The bundled `claude` CLI does not raise on a dead credential. It exits 0, the terminal
`result` event carries `is_error: false`, and the refusal arrives as the assistant's
answer. `classify_result_event` reads ONLY `is_error`, so that stream classifies as a
clean run — and `_parse_worker_result` then reports the ticket BLOCKED with
`agent: no changes produced`. The board says the agent looked and found nothing to do.
It never ran.

THE FIX IS A SECOND, WIDER CLASSIFIER — `runtime_claude.classify_worker_result_event`,
wired at `main.py:2158` ONLY (the claude branch of `_classify_stream_failure`), because
that is the one caller whose question is "did the agent really run?".

WHY NOT WIDEN `classify_result_event`. It is the SHARED constructor for every claude run
in this runner (`ClaudeRuntime._result`) and it also sets `RuntimeResult.status`. A text
sniff there would put a false positive on every stage at once, including ones that
legitimately answer questions about 401s. Its current behaviour is frozen below so a
later refactor cannot quietly widen it.

THE GUARD, and why it makes a false positive harmless BY CONSTRUCTION:
ZERO `tool_use` events in the stream ⇒ may classify auth; ANY `tool_use` ⇒ suppress.
This is the same shape as `tool_calls > 0` in `sdk_result.turn_result` — protocol
evidence, suppress-only, unforgeable by a dead credential whose refusal IS the whole
reply. The destructive branch downstream (`_parse_worker_result:2730` refusing
commit-on-behalf, leaving the agent's edits on disk for `_reset_tree()` to destroy)
requires Write/Edit calls to have happened. Those ARE `tool_use` events. So the one
branch that can lose work is exactly the branch where the guard is disarmed.

WHY THE SEAM MUST ANSWER 'infra' AND NOT 'auth'. `_parse_worker_result` tests
`== 'infra'` and rewrites ANYTHING else to `('agent', 'no changes produced')`,
discarding the message — the runner's taxonomy only answers "did the agent really run?".
The codex and pi branches of `_classify_stream_failure` already fold to 'infra'
for exactly this reason, and say so in their comments (main.py:2168, 2196). A classifier
that returned 'auth' here would be diagnosing correctly and then throwing the diagnosis
away, which is the failure this layer exists to fix.

Run: python3 -m unittest runner.tests.test_worker_auth_belt
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import main as rm
    import runtime_claude as rc
except ImportError:  # pragma: no cover - flat/package dual import
    from runner import main as rm
    from runner.runtime import claude as rc

CLAUDE_MODEL = 'claude-opus-5-5'
CODEX_MODEL = 'gpt-6.1-terra'
GEMINI_MODEL = 'gemini-4-hydrogen'

REFUSAL_401 = 'Failed to authenticate. API Error: 401 OAuth access token is invalid.'
REFUSAL_SIGNED_OUT = 'Not logged in · Please run /login'
_AUTH_WORDS = re.compile(r'sign[- ]?in|auth|credential|log ?in', re.I)

# A worker turn that really did the work and whose closing sentence merely READS
# auth-shaped. This is the false positive that costs a whole ticket's work.
REAL_WORK_AUTH_PROSE = 'Not logged in state is now cleared in session.py on sign-out.'


def _wire(evt):
    return json.dumps(evt, separators=(',', ':')) + '\n'


def claude_worker_stream(assistant_text, *, tool_uses=(), is_error=False):
    """The lines a `claude -p --output-format stream-json --verbose` worker run emits.

    `tool_uses` are tool NAMES; each becomes its own assistant event carrying a
    `tool_use` content item plus the matching `tool_result`, which is the shape
    test_handoff.py already pins as real Claude Code output."""
    lines = [_wire({'type': 'system', 'subtype': 'init', 'session_id': 's1', 'tools': []})]
    for i, name in enumerate(tool_uses):
        lines.append(
            _wire(
                {
                    'type': 'assistant',
                    'message': {
                        'role': 'assistant',
                        'content': [{'type': 'tool_use', 'id': f't{i}', 'name': name, 'input': {}}],
                    },
                }
            )
        )
        lines.append(
            _wire(
                {
                    'type': 'user',
                    'message': {
                        'role': 'user',
                        'content': [
                            {'type': 'tool_result', 'tool_use_id': f't{i}', 'content': 'ok'}
                        ],
                    },
                }
            )
        )
    lines.append(
        _wire(
            {
                'type': 'assistant',
                'message': {
                    'role': 'assistant',
                    'content': [{'type': 'text', 'text': assistant_text}],
                },
            }
        )
    )
    lines.append(
        _wire(
            {
                'type': 'result',
                'subtype': 'success',
                'is_error': is_error,
                'result': assistant_text,
                'num_turns': 1,
            }
        )
    )
    return lines


def wce():
    """`runtime_claude.classify_worker_result_event`, resolved LAZILY — it does not
    exist yet, and a module-scope reference would collapse every behaviour pinned here
    into one AttributeError at import."""
    return rc.classify_worker_result_event


# ── the frozen table: what `classify_result_event` does TODAY ────────────────
# It is the shared constructor for every claude run in the runner. Nothing in this
# change may move a single row of it.
AUTH_IS_ERROR = [
    _wire(
        {'type': 'result', 'is_error': True, 'api_error_status': 401, 'result': 'invalid x-api-key'}
    )
]
GENERIC_IS_ERROR = [
    _wire({'type': 'result', 'is_error': True, 'api_error_status': 529, 'result': 'Overloaded'})
]
CLEAN = [_wire({'type': 'result', 'is_error': False, 'result': 'done', 'num_turns': 3})]
NO_RESULT_EVENT = [_wire({'type': 'assistant', 'message': {'content': [{'type': 'text', 't': 1}]}})]
AUTH_AS_ANSWER = claude_worker_stream(REFUSAL_401)


class ClassifyResultEventIsFrozenTest(unittest.TestCase):
    """The shared constructor's behaviour, row by row. If a later refactor 'simplifies'
    the two classifiers into one, this is what goes red first."""

    def test_an_is_error_auth_event_is_infra(self):
        kind, message = rc.classify_result_event(AUTH_IS_ERROR)
        self.assertEqual(kind, 'infra')
        self.assertIn('rejected the API key', message)

    def test_an_is_error_generic_event_is_infra(self):
        kind, message = rc.classify_result_event(GENERIC_IS_ERROR)
        self.assertEqual(kind, 'infra')
        self.assertIn('Overloaded', message)

    def test_a_clean_result_event_is_unclassified(self):
        self.assertEqual(rc.classify_result_event(CLEAN), ('', ''))

    def test_no_result_event_is_unclassified(self):
        self.assertEqual(rc.classify_result_event(NO_RESULT_EVENT), ('', ''))
        self.assertEqual(rc.classify_result_event([]), ('', ''))

    def test_a_401_answered_as_the_reply_stays_unclassified_here(self):
        """THE ROW THAT MUST NOT MOVE. `is_error` is false, so this function says the
        run was clean — and that is correct FOR THIS FUNCTION. Widening it here would
        put a text sniff on every claude stage in the runner at once."""
        self.assertEqual(rc.classify_result_event(AUTH_AS_ANSWER), ('', ''))

    def test_the_runtime_result_it_builds_stays_ok(self):
        """The same freeze one layer up: `ClaudeRuntime._result` must keep reporting a
        401-as-answer run as status 'ok' with no error_kind. Anything else is the wider
        classifier having leaked into the shared constructor."""
        completed = subprocess.CompletedProcess(
            ['claude'], 0, stdout=''.join(AUTH_AS_ANSWER), stderr=''
        )
        with mock.patch.object(rc.subprocess, 'run', return_value=completed):
            res = rc.RUNTIME.run(prompt='P', model=CLAUDE_MODEL, stream=False)
        self.assertEqual((res.status, res.error_kind, res.error_message), ('ok', '', ''))


class ClassifyWorkerResultEventTest(unittest.TestCase):
    """The wider classifier: everything the shared one catches, plus the 401-as-answer."""

    def test_it_is_a_superset_of_the_shared_classifier(self):
        # It REPLACES `classify_result_event` at main.py:2158, so every verdict that
        # function already produces has to survive the swap byte for byte — otherwise
        # test_worker_result.py's existing infra coverage silently stops meaning
        # anything.
        for lines in (AUTH_IS_ERROR, GENERIC_IS_ERROR, CLEAN, NO_RESULT_EVENT, []):
            with self.subTest(lines=lines[:1]):
                self.assertEqual(wce()(lines), rc.classify_result_event(lines))

    def test_a_401_answered_as_the_work_is_classified(self):
        for refusal in (REFUSAL_401, REFUSAL_SIGNED_OUT):
            with self.subTest(refusal=refusal[:32]):
                kind, message = wce()(claude_worker_stream(refusal))
                self.assertTrue(kind, 'a dead credential read as a clean run')
                self.assertRegex(message, _AUTH_WORDS)

    def test_any_tool_use_suppresses_the_classification(self):
        """THE LOAD-BEARING GUARD. A stream that called a tool ran on a live credential,
        whatever its prose looks like — and the suppressed branch is the only one that
        can destroy work."""
        lines = claude_worker_stream(REFUSAL_401, tool_uses=('Read', 'Edit'))
        self.assertEqual(wce()(lines), ('', ''))

    def test_real_work_whose_closing_prose_reads_auth_shaped_is_not_a_refusal(self):
        lines = claude_worker_stream(REAL_WORK_AUTH_PROSE, tool_uses=('Edit',))
        self.assertEqual(wce()(lines), ('', ''))

    def test_the_RESULT_marker_suppresses_the_classification_too(self):
        """THE SECOND PROTOCOL GUARD, and the case the tool guard does not reach. A
        worker that legitimately changed nothing — BLOCKED, or a ticket already
        satisfied — makes ZERO tool calls, so the text sniff is armed; if its answer
        also LEADS with auth vocabulary it classified 'infra', and `_retry_blocked_ticket`
        fail-fasts on 'infra', spending both retries of a doable ticket on a diagnosis
        nobody checked. A dead credential never emits the marker: its refusal IS the
        whole reply. Same suppress-only shape as `review_gate`'s `<<<ISSUES>>>` guard."""
        for status, notes in (
            ('BLOCKED', 'the file named by the ticket does not exist'),
            ('IMPLEMENTED', 'already handled on the branch'),
        ):
            with self.subTest(status=status):
                answer = (
                    f'{REAL_WORK_AUTH_PROSE}\n<<<RESULT>>>\n'
                    f'{{"status":"{status}","files":[],"notes":"{notes}"}}\n<<<END>>>'
                )
                lines = claude_worker_stream(answer)
                self.assertTrue(
                    rc._auth_detect.detect_auth_failure(answer),
                    'the fixture stopped tripping the text sniff — it pins nothing now',
                )
                self.assertEqual(wce()(lines), ('', ''))
                self.assertIsNotNone(
                    rm._extract_marker_json(lines), 'the marker the guard reads is not there'
                )

    def test_a_refusal_is_still_classified_when_no_marker_is_present(self):
        """The suppressor may only ever SUPPRESS. Without a marker the 401-as-answer
        stream classifies exactly as before."""
        kind, _ = wce()(claude_worker_stream(REFUSAL_401))
        self.assertEqual(kind, 'infra')

    def test_an_is_error_auth_event_still_wins_even_with_tool_use(self):
        """The guard is suppress-only for the TEXT sniff. A CLI that explicitly reported
        `is_error` + 401 is not a text judgement call, and suppressing it would be a
        regression in the coverage test_worker_result.py already has."""
        kind, _ = wce()(claude_worker_stream('done', tool_uses=('Edit',)) + AUTH_IS_ERROR)
        self.assertEqual(kind, 'infra')


class StreamFailureSeamTest(unittest.TestCase):
    """`main._classify_stream_failure` — the ONE wiring site, and the taxonomy it owes."""

    def test_the_claude_branch_reports_infra_and_says_why(self):
        kind, message = rm._classify_stream_failure(claude_worker_stream(REFUSAL_401), CLAUDE_MODEL)
        # 'infra' specifically: _parse_worker_result tests `== 'infra'` and rewrites
        # everything else to ('agent', 'no changes produced'), throwing the message away.
        self.assertEqual(kind, 'infra')
        self.assertRegex(message, _AUTH_WORDS)

    def test_a_model_free_call_takes_the_claude_branch_too(self):
        # `model=None` defaults to the claude dialect, and _parse_worker_result passes
        # `ticket.get('_model')` — which is absent on plenty of tickets.
        self.assertEqual(rm._classify_stream_failure(claude_worker_stream(REFUSAL_401))[0], 'infra')

    def test_tool_use_keeps_the_seam_silent(self):
        lines = claude_worker_stream(REFUSAL_401, tool_uses=('Edit',))
        self.assertEqual(rm._classify_stream_failure(lines, CLAUDE_MODEL), ('', ''))

    def test_the_codex_branch_is_untouched(self):
        """ONLY the claude branch. codex and pi have their own failure vocabulary;
        a claude text sniff applied to them would classify their ordinary answers."""
        lines = [
            _wire({'type': 'thread.started', 'thread_id': 't'}),
            _wire(
                {
                    'type': 'item.completed',
                    'item': {'id': 'i0', 'type': 'agent_message', 'text': REFUSAL_401},
                }
            ),
            _wire({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 2}}),
        ]
        self.assertEqual(rm._classify_stream_failure(lines, CODEX_MODEL), ('', ''))

    def test_the_pi_branch_is_untouched(self):
        message = {
            'role': 'assistant',
            'content': [{'type': 'text', 'text': REFUSAL_401}],
            'stopReason': 'stop',
        }
        lines = [_wire({'type': 'message_end', 'message': message})]
        self.assertEqual(rm._classify_stream_failure(lines, GEMINI_MODEL), ('', ''))


class SeamIdentityTest(unittest.TestCase):
    """main.py aliases both moved parsers (`_extract_run_metrics`,
    `_classify_result_event`) so `runner.main.<name>` keeps resolving and every
    monkeypatch the suite applies to `main` still reaches the code. The new classifier
    joins that convention or it is the one seam nobody can patch."""

    def test_main_exposes_the_worker_classifier(self):
        self.assertIs(rm._classify_worker_result_event, rc.classify_worker_result_event)

    def test_the_existing_aliases_are_unmoved(self):
        self.assertIs(rm._classify_result_event, rc.classify_result_event)
        self.assertIs(rm._extract_run_metrics, rc.extract_run_metrics)


class CommitOnBehalfSurvivesTest(unittest.TestCase):
    """THE DESTRUCTIVE BRANCH, end to end on a real repo.

    `_parse_worker_result` commits an agent's uncommitted work only when the stream
    shows no infra failure. A false auth positive there means the edits are never
    committed, the ticket is BLOCKED, and `_reset_tree()` deletes the work. The guard
    makes that unreachable: committing requires edits, edits are tool_use events, and
    any tool_use disarms the sniff."""

    def _repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        def git(*a):
            return subprocess.run(
                ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', '-C', tmp.name, *a],
                check=True,
                capture_output=True,
                text=True,
            )

        git('init')
        git('commit', '--allow-empty', '-m', 'base')
        base = git('rev-parse', 'HEAD').stdout.strip()
        with open(os.path.join(tmp.name, 'session.py'), 'w', encoding='utf-8') as f:
            f.write('cleared = True\n')
        return tmp.name, base

    def test_edited_work_whose_prose_reads_auth_shaped_is_still_committed(self):
        cwd, base = self._repo()
        marker = json.dumps({'status': 'IMPLEMENTED', 'notes': 'cleared the flag'})
        lines = claude_worker_stream(
            f'{REAL_WORK_AUTH_PROSE}\n\n<<<RESULT>>>\n{marker}\n<<<END>>>',
            tool_uses=('Edit',),
        )
        result = rm._parse_worker_result(
            lines, cwd, {'id': 'T-1', 'raw_markdown': '', '_model': CLAUDE_MODEL}, base
        )
        self.assertEqual(result.status, 'IMPLEMENTED')
        self.assertEqual(result.files, ['session.py'])

    def test_a_genuine_refusal_with_no_tool_use_is_reported_as_infra(self):
        cwd, base = self._repo()
        result = rm._parse_worker_result(
            claude_worker_stream(REFUSAL_401),
            cwd,
            {'id': 'T-1', 'raw_markdown': '', '_model': CLAUDE_MODEL},
            base,
        )
        self.assertEqual(result.status, 'BLOCKED')
        self.assertEqual(result.error_kind, 'infra')
        self.assertRegex(result.notes, _AUTH_WORDS)
        # The old, wrong report. It said the agent looked and found nothing to do.
        self.assertNotIn('no changes produced', result.notes)


if __name__ == '__main__':
    unittest.main()
