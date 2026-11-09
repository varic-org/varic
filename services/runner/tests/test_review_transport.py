"""FINDING A: the review sites parse the WIRE, not the answer — so every clean review
reports one phantom issue.

Both review sites call `_parse_review_issues(res.text)`. `res` came from `run_model`
with `output=_UNSET`, which reaches `runtime_claude.PROFILE`'s default
`output='stream-json'` (runtime_claude.py:151,200), and `RuntimeResult.text` is
`''.join(lines)` (runtime.py:60-62). So the text being parsed is newline-delimited
JSON, and the reviewer's block arrives JSON-ESCAPED:

    {"type":"assistant","message":{"content":[{"type":"text",
     "text":"...<<<ISSUES>>>\\nNONE\\n<<<END>>>"}]}}

`<<<ISSUES>>>(.*?)<<<END>>>` still matches — across the escaped bytes. `group(1)` is
the four characters `\\nNONE\\n`, `.splitlines()` sees ONE line, and `line.upper() ==
'NONE'` is False because the line is `\\nNONE\\n`, not `NONE`. The NONE filter is
correct; it never sees NONE. Measured against the shipped function:

    parsed from RAW stream-json : ['\\\\nNONE\\\\n']   <- one phantom issue
    parsed from extracted prose : []                   <- correct

Consequence: a clean bughunter/architect review returns one "issue" whose text is
`\\nNONE\\n`, and `_fix_attempt` is driven with that string as the bug to fix.

WHY THE SUITE DID NOT CATCH IT — this is the R1 failure in `docs/BUILDING_SMART_FEATURES.md`
(if the model is part of the feature, the model is part of the test). Every existing
fixture fakes the transport: `test_review.py:32-47` hands `_parse_review_issues` bare
prose, and `test_knowledge_injection.py:165` returns `MagicMock(text='<<<ISSUES>>>\\nNONE
\\n<<<END>>>')` — a shape the claude adapter cannot produce. So this module builds its
results the way the RUNTIME builds them: canned stdout through `ClaudeRuntime.run`,
never a hand-written string.

Run: python3 -m unittest runner.tests.test_review_transport
"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
try:
    import main as rm
    import review as rv
    import runtime_claude as rc
except ImportError:
    from runner import main as rm
    from runner import review as rv
    from runner.runtime import claude as rc

MODEL = 'claude-opus-4-8'
CLEAN = 'Reviewed the diff end to end. No correctness bugs.\n\n<<<ISSUES>>>\nNONE\n<<<END>>>'
FINDING = (
    'One real problem.\n\n<<<ISSUES>>>\n'
    'mergeops.py:88 divides by len(files) without guarding the empty list\n'
    '<<<END>>>'
)
ONE_FINDING = ['mergeops.py:88 divides by len(files) without guarding the empty list']


def claude_stream(assistant_text):
    """The lines a real `claude --output-format stream-json --verbose` run emits for a
    one-shot review: an init event, the assistant turn, the terminal result event.
    Shapes copied from test_handoff.py's stream fixtures — nothing hand-escaped."""
    events = [
        {'type': 'system', 'subtype': 'init', 'session_id': 's1', 'tools': []},
        {
            'type': 'assistant',
            'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': assistant_text}]},
        },
        {
            'type': 'result',
            'subtype': 'success',
            'is_error': False,
            'result': assistant_text,
            'total_cost_usd': 0.0,
            'num_turns': 1,
        },
    ]
    return [json.dumps(e, separators=(',', ':')) + '\n' for e in events]


def runtime_result(lines):
    """The RuntimeResult the ADAPTER builds from those lines — not one assembled by
    hand. This is the whole point of the module: `.text` is `''.join(lines)`, so the
    review sites read the wire, and the test must too."""
    completed = subprocess.CompletedProcess(['claude'], 0, stdout=''.join(lines), stderr='')
    with mock.patch.object(rc.subprocess, 'run', return_value=completed):
        return rc.RUNTIME.run(prompt='P', model=MODEL, stream=False)


class TransportShapeTest(unittest.TestCase):
    """The premise, asserted rather than assumed: what a review site actually holds."""

    def test_the_review_sites_read_raw_stream_json(self):
        res = runtime_result(claude_stream(CLEAN))
        # If this ever stops being true the rest of the module is testing nothing —
        # e.g. someone set output='text' at the call sites, which is a different fix.
        self.assertTrue(res.text.lstrip().startswith('{'), 'res.text is no longer JSON lines')
        self.assertIn('<<<ISSUES>>>\\nNONE\\n<<<END>>>', res.text, 'block is not JSON-escaped')

    def test_parsing_the_extracted_answer_is_the_correct_reading(self):
        """The other half of the premise: `assistant_text_for` recovers the reviewer's
        real prose, and the SAME parser then gets the answer right.

        Deliberately NOT `assertEqual(parse(res.text), ['\\\\nNONE\\\\n'])`. That would
        pin the defect: it passes today, and it would go red if the bug were closed at
        the parser instead of at the sites — which is a different (and worse) fix, but
        not one a test should forbid on its own authority. The measured phantom is in
        the module docstring, where it documents without constraining."""
        res = runtime_result(claude_stream(CLEAN))
        self.assertEqual(rm._parse_review_issues(rv.assistant_text_for(res, MODEL)), [])


class _ReviewSiteTest(unittest.TestCase):
    """Shared driver: run one review site with a canned diff and a canned model reply."""

    def _issues(self, fn, assistant_text):
        res = runtime_result(claude_stream(assistant_text))
        diff = subprocess.CompletedProcess(['git'], 0, stdout='diff --git a/a b/a\n+x\n', stderr='')
        with (
            mock.patch.object(rm, 'run_model', return_value=res),
            mock.patch.object(rm.subprocess, 'run', return_value=diff),
            mock.patch.object(rm, '_BUGHUNTER_PERSONA', 'BUGHUNTER'),
            mock.patch.object(rm, '_ARCHITECT_PERSONA', 'ARCHITECT'),
        ):
            return fn(
                {'id': 'T-1', 'raw_markdown': 'do the thing'},
                '/tmp/x',
                'HEAD~1',
                MODEL,
                'http://x',
                'tok',
            )


class BughunterReviewOverTheRealTransportTest(_ReviewSiteTest):
    def test_a_clean_review_yields_no_issues(self):
        self.assertEqual(self._issues(rm._bughunter_review, CLEAN), [])

    def test_a_real_finding_yields_exactly_that_finding(self):
        self.assertEqual(self._issues(rm._bughunter_review, FINDING), ONE_FINDING)


class ArchitectReviewOverTheRealTransportTest(_ReviewSiteTest):
    def test_a_clean_review_yields_no_issues(self):
        self.assertEqual(self._issues(rv._architect_review, CLEAN), [])

    def test_a_real_finding_yields_exactly_that_finding(self):
        self.assertEqual(self._issues(rv._architect_review, FINDING), ONE_FINDING)


if __name__ == '__main__':
    unittest.main()
