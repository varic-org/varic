"""The pre-map must read the runtime that actually ran it.

Dispatch went vendor-aware everywhere; result PARSING was converted only at some
call sites. Three misses, each with a different face: the fast path spent a one-shot
and discarded it, the scan posted JSON-escaped markdown, and this one handed the
worker raw event scaffolding with sherlock's structured handoff silently dropped
(seen live: "could not extract assistant text ... structured handoff disabled").
"""

import unittest

try:
    import main as rm
except ImportError:
    from runner import main as rm


class _Res:
    def __init__(self, text='', lines=None):
        self.text = text
        self.lines = lines or []


CODEX_MAP = (
    'CODEBASE MAP\n\nThe login copy lives in LoginForm.tsx.\n\n'
    '```json\n{"relevant_files": ["src/app/components/LoginForm.tsx"], '
    '"where_to_change": "line 172", "conventions": [], "risks": [], "notes": ""}\n```'
)


def codex_stream(text):
    import json

    return [
        'Reading additional input from stdin...\n',
        json.dumps({'type': 'thread.started', 'thread_id': 't'}) + '\n',
        json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': text}})
        + '\n',
        json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 9, 'output_tokens': 3}})
        + '\n',
    ]


class AssistantTextDispatchTest(unittest.TestCase):
    def test_codex_result_is_read_by_the_codex_extractor(self):
        res = _Res(text=''.join(codex_stream(CODEX_MAP)), lines=codex_stream(CODEX_MAP))
        got = rm.assistant_text_for(res, 'gpt-6.1-terra')
        self.assertIn('The login copy lives in LoginForm.tsx.', got)
        # THE POINT: clean prose, not the raw JSONL scaffolding.
        self.assertNotIn('"type":"item.completed"', got)
        self.assertNotIn('thread.started', got)

    def test_claude_result_still_uses_the_claude_parser(self):
        import json

        lines = [
            json.dumps(
                {
                    'type': 'assistant',
                    'message': {'content': [{'type': 'text', 'text': 'claude prose here'}]},
                }
            )
            + '\n'
        ]
        res = _Res(text=''.join(lines), lines=lines)
        self.assertIn('claude prose here', rm.assistant_text_for(res, 'claude-sonnet-5-5'))

    def test_no_model_defaults_to_claude_unchanged(self):
        import json

        lines = [
            json.dumps(
                {
                    'type': 'assistant',
                    'message': {'content': [{'type': 'text', 'text': 'legacy path'}]},
                }
            )
            + '\n'
        ]
        self.assertIn('legacy path', rm.assistant_text_for(_Res(''.join(lines), lines), None))

    def test_the_structured_handoff_survives_on_codex(self):
        """The concrete loss: sherlock's relevant_files/where_to_change never reached
        the worker, because the regex ran against escaped JSON instead of prose."""
        res = _Res(text=''.join(codex_stream(CODEX_MAP)), lines=codex_stream(CODEX_MAP))
        text = rm.assistant_text_for(res, 'gpt-6.1-terra')
        handoff = rm._parse_premap_handoff(text)
        self.assertTrue(rm._handoff_has_content(handoff))
        self.assertIn('src/app/components/LoginForm.tsx', handoff.relevant_files)

    def test_unparseable_output_still_fails_soft(self):
        self.assertEqual(rm.assistant_text_for(_Res('not json at all', []), 'gpt-6.1-terra'), '')


if __name__ == '__main__':
    unittest.main()


class GeminiOnPiPremapTest(unittest.TestCase):
    """A Gemini pre-map runs on pi. A vendor that never answered is reported as that and is
    never handed to the worker as its map; real text is read off pi's own events."""

    def _lines(self, fixture):
        import os

        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', fixture)
        with open(path) as f:
            return f.readlines()

    def _premap(self, fixture):
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        lines = self._lines(fixture)
        res = _Res(text=''.join(lines), lines=lines)
        out = io.StringIO()
        # The CLI route on pi; an API-key Gemini pre-map otherwise runs on the owned HTTP loop.
        rvv = rm._seam_module('review_vendor')
        with (
            mock.patch.object(rm, 'run_model', return_value=res),
            mock.patch.object(rm, '_SHERLOCK_PERSONA', 'persona'),
            mock.patch.object(rvv, 'lit_provider_for', return_value=None),
            redirect_stdout(out),
        ):
            pack = rm._sherlock_premap(
                {'id': 'S3-001', 'raw_markdown': 'do it'},
                '/w',
                'gemini-4-hydrogen',
                'http://x',
                't',
            )
        return pack, out.getvalue()

    def test_a_vendor_that_never_answered_is_reported_as_one_and_is_not_the_map(self):
        pack, said = self._premap('pi_1_0_2_unreachable.jsonl')
        self.assertEqual(pack, '')
        self.assertIn('the model vendor: Connection error.', said)
        self.assertIn('skipping', said)
        self.assertNotIn('schema shift', said)

    def test_real_text_events_are_still_read(self):
        lines = self._lines('pi_1_0_2_read_only.jsonl')
        self.assertEqual(
            rm.assistant_text_for(_Res(lines=lines), 'gemini-4-hydrogen'),
            'The deploy uses port 7431.',
        )
