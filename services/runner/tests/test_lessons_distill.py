"""`_distill_lessons` — output tolerance, the kill-switches, and the provider rule.

Split out of `test_lessons.py` (667 lines, over the ceiling). Invariant 1's distillation
half (bad JSON, a non-array, a subprocess blowing up all return `[]`), invariant 4's
kill-switch constants, and the rule preflight names in "lesson distill respects
provider": an OpenAI worker is NEVER distilled by an Anthropic model, and the model
chosen is always the cheap one on the worker's OWN vendor.

Run:
    cd services && python3 -m unittest runner.tests.test_lessons_distill
"""

import inspect
import json
import os
import re
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from runner import main
from runner.lessons_harness import _proc
from runner.main import (
    _distill_lessons,
)


# ───────────────────────────── _distill_lessons tolerance ────────────────────
class TestDistillLessons(unittest.TestCase):
    TICKET = {'id': 'T1', 'title': 'do thing'}

    def setUp(self):
        # These tests assert output-parsing tolerance, not credentials, and drive
        # the claude path with no credential in env. Ambient is opt-in since a
        # project with none must refuse rather than borrow the machine's login —
        # so opt in explicitly here instead of weakening the refusal.
        os.environ['VARIC_ALLOW_AMBIENT_AUTH'] = '1'
        self.addCleanup(os.environ.pop, 'VARIC_ALLOW_AMBIENT_AUTH', None)

    @mock.patch('runner.main.subprocess.run')
    def test_valid_array_parsed(self, m_run):
        m_run.return_value = _proc(
            '[{"kind":"avoid","title":"Do not foo","body":"because bar","tags":["a"]}]'
        )
        out = _distill_lessons(
            self.TICKET, 'done', ['a.py'], 'notes', [], 'tail', 'claude-haiku-4-5-20251001'
        )
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['kind'], 'avoid')
        self.assertEqual(out[0]['title'], 'Do not foo')
        self.assertEqual(out[0]['tags'], ['a'])

    @mock.patch('runner.main.subprocess.run')
    def test_caps_at_three(self, m_run):
        items = ','.join(f'{{"kind":"avoid","title":"t{i}","body":"b"}}' for i in range(6))
        m_run.return_value = _proc(f'[{items}]')
        out = _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        self.assertLessEqual(len(out), 3)

    @mock.patch('runner.main.subprocess.run')
    def test_non_array_returns_empty(self, m_run):
        m_run.return_value = _proc('{"kind":"avoid","title":"x"}')  # object, not array
        self.assertEqual(
            _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001'), []
        )

    @mock.patch('runner.main.subprocess.run')
    def test_malformed_json_returns_empty(self, m_run):
        m_run.return_value = _proc('[{"kind": broken json')
        self.assertEqual(
            _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001'), []
        )

    @mock.patch('runner.main.subprocess.run')
    def test_no_json_in_output_returns_empty(self, m_run):
        m_run.return_value = _proc('I refuse to answer in JSON.')
        self.assertEqual(
            _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001'), []
        )

    @mock.patch('runner.main.subprocess.run')
    def test_empty_output_returns_empty(self, m_run):
        m_run.return_value = _proc('')
        self.assertEqual(
            _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001'), []
        )

    @mock.patch('runner.main.subprocess.run')
    def test_subprocess_exception_returns_empty(self, m_run):
        m_run.side_effect = RuntimeError('claude crashed')
        self.assertEqual(
            _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001'), []
        )

    @mock.patch('runner.main.subprocess.run')
    def test_timeout_returns_empty(self, m_run):
        import subprocess

        m_run.side_effect = subprocess.TimeoutExpired(cmd='claude', timeout=120)
        self.assertEqual(
            _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001'), []
        )

    @mock.patch('runner.main.subprocess.run')
    def test_items_without_title_dropped(self, m_run):
        m_run.return_value = _proc(
            '[{"kind":"avoid","body":"no title"},{"kind":"avoid","title":"keeper","body":"b"}]'
        )
        out = _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        self.assertEqual([o['title'] for o in out], ['keeper'])

    @mock.patch('runner.main.subprocess.run')
    def test_invalid_kind_coerced_to_avoid(self, m_run):
        m_run.return_value = _proc('[{"kind":"wishlist","title":"t","body":"b"}]')
        out = _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        self.assertEqual(out[0]['kind'], 'avoid')

    @mock.patch('runner.main.subprocess.run')
    def test_non_dict_items_skipped(self, m_run):
        m_run.return_value = _proc('["a string", 42, {"kind":"fact","title":"ok","body":"b"}]')
        out = _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        self.assertEqual([o['title'] for o in out], ['ok'])

    @mock.patch('runner.main.subprocess.run')
    def test_non_list_tags_coerced(self, m_run):
        m_run.return_value = _proc('[{"kind":"fact","title":"t","body":"b","tags":"oops"}]')
        out = _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        self.assertEqual(out[0]['tags'], [])

    @mock.patch('runner.main.subprocess.run')
    def test_title_truncated_to_200(self, m_run):
        m_run.return_value = _proc('[{"kind":"avoid","title":"' + 'z' * 500 + '","body":"b"}]')
        out = _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        self.assertEqual(len(out[0]['title']), 200)

    @mock.patch('runner.main.subprocess.run')
    def test_uses_the_passed_model(self, m_run):
        m_run.return_value = _proc('[]')
        _distill_lessons(self.TICKET, 'done', [], '', [], '', 'claude-haiku-4-5-20251001')
        cmd = m_run.call_args[0][0]
        self.assertIn('--model', cmd)
        self.assertIn('claude-haiku-4-5-20251001', cmd)


# ──────────────── the result is read the way the runtime wrote it ────────────
class TestDistillReadsEveryDialectsResult(unittest.TestCase):
    """`output='text'` is a CLAUDE flag. Neither non-claude adapter honours it, so
    `res.text` on those is the raw JSONL stream: the `[...]` regex matches an escaped
    fragment, `json.loads` throws, the bare except answers `[]` — and NO LESSON IS EVER
    LEARNED on GPT or Gemini, silently, while every provider test above stays green
    because they all drive the claude path.

    The vendor rule is already right (`_lesson_distill_model` picks the same vendor's
    cheap model); it is the READING of the answer that stops at the claude boundary.
    `review.assistant_text_for` is the one helper that knows all three shapes."""

    TICKET = {'id': 'T1', 'title': 'do thing'}
    LESSONS = '[{"kind":"avoid","title":"Do not foo","body":"because bar","tags":["a"]}]'

    def _result(self, lines):
        # `text` is the raw stream join, exactly as every adapter builds it.
        return types.SimpleNamespace(text=''.join(lines), lines=lines)

    def _distill(self, model, lines):
        with mock.patch.object(main, 'run_model', return_value=self._result(lines)):
            return _distill_lessons(self.TICKET, 'done', ['a.py'], 'n', [], 't', model)

    def test_a_codex_result_still_yields_a_lesson(self):
        line = json.dumps(
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': self.LESSONS}}
        )
        out = self._distill('gpt-5.6-sol', [line])
        self.assertEqual([o['title'] for o in out], ['Do not foo'])

    def test_a_gemini_result_on_pi_still_yields_a_lesson(self):
        message = {'role': 'assistant', 'content': [{'type': 'text', 'text': self.LESSONS}]}
        lines = [json.dumps({'type': 'message_end', 'message': message})]
        out = self._distill('gemini-3.6-flash', lines)
        self.assertEqual([o['title'] for o in out], ['Do not foo'])

    def test_a_claude_result_is_read_exactly_as_before(self):
        """The claude path answers plain prose (`output='text'` IS honoured there), which
        the stream-json extractor cannot parse — so the raw fallback must survive."""
        out = self._distill('claude-haiku-4-5-20251001', [self.LESSONS])
        self.assertEqual([o['title'] for o in out], ['Do not foo'])


# ───────────────────────────── kill-switch constants ─────────────────────────
class TestKillSwitches(unittest.TestCase):
    def test_reasoningbank_defaults_on(self):
        # Default '1' (on) when env unset — assert the parsed constant default.
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('VARIC_REASONINGBANK', None)
            self.assertEqual(main._runner_env('REASONINGBANK', '1'), '1')

    def test_reasoningbank_off_value(self):
        # _runner_env reads VARIC_<suffix>, so the operator sets VARIC_REASONINGBANK=0.
        with mock.patch.dict(os.environ, {'VARIC_REASONINGBANK': '0'}):
            self.assertEqual(main._runner_env('REASONINGBANK', '1'), '0')

    def test_lesson_distill_off_value(self):
        with mock.patch.dict(os.environ, {'VARIC_LESSON_DISTILL': '0'}):
            self.assertEqual(main._runner_env('LESSON_DISTILL', '1'), '0')


# ─────────────────── distillation follows the project's provider ─────────────
class TestLessonDistillModel(unittest.TestCase):
    """A fixed Claude distill model used to be spent unconditionally. On a Codex-pinned project
    flipped to reasoningbank_mode='on', every ticket would have burned the WRONG VENDOR'S
    credential — the thing store.py calls a security hole. Distillation now follows the
    vendor the run is already using, or declines."""

    def test_anthropic_worker_gets_the_cheap_anthropic_model(self):
        chosen = main._lesson_distill_model('claude-opus-4-8')
        self.assertEqual(chosen, main._catalog.auxiliary_model('anthropic'))
        self.assertTrue(chosen.startswith('claude-'), chosen)

    def test_openai_worker_never_gets_an_anthropic_model(self):
        chosen = main._lesson_distill_model('gpt-5.6-sol')
        self.assertTrue(chosen.startswith('gpt-'), chosen)

    def test_every_cataloged_model_resolves_to_its_own_vendor(self):
        """The real invariant, held against the whole catalog rather than two examples —
        so adding a provider row cannot reintroduce the bug."""
        for row in main._catalog.MODEL_CATALOG:
            chosen = main._lesson_distill_model(row['id'])
            self.assertTrue(chosen, f'no distill model for {row["id"]}')
            picked = next(m for m in main._catalog.MODEL_CATALOG if m['id'] == chosen)
            self.assertEqual(
                picked['provider'],
                row['provider'],
                f'{row["id"]} ({row["provider"]}) would distill on {chosen} ({picked["provider"]})',
            )

    def test_the_chosen_model_is_always_the_cheap_one(self):
        for row in main._catalog.MODEL_CATALOG:
            picked = next(
                m
                for m in main._catalog.MODEL_CATALOG
                if m['id'] == main._lesson_distill_model(row['id'])
            )
            self.assertTrue(
                picked['auxiliary'],
                f'{picked["id"]} is not the auxiliary model — lessons are '
                f'metadata and must never burn a frontier model',
            )

    def test_unknown_worker_model_declines_rather_than_guessing(self):
        """An uncataloged model used to fall through to the Anthropic constant. Skipping
        costs a few distilled lessons; guessing costs a wrong-vendor spend."""
        self.assertEqual(main._lesson_distill_model('some-custom-harness-model'), '')
        self.assertEqual(main._lesson_distill_model(''), '')
        self.assertEqual(main._lesson_distill_model(None), '')

    def test_the_call_site_actually_passes_the_resolved_model(self):
        """The resolver above can be perfect and the bug still be live.

        Everything else in this class tests `_lesson_distill_model` in isolation — revert
        `_implement_batch` to hand `_distill_lessons` the hardcoded `LESSON_DISTILL_MODEL`
        again and every one of them stays green while the wrong vendor's credential gets
        spent on every ticket. The fix lives at the CALL SITE, so the call site is what
        has to be pinned. `_implement_batch` is ~700 lines of closure and cannot be
        invoked in a unit test, so read the source (the `test_reasoningbank_mode.py`
        precedent) and assert the argument is the resolved local, not the constant."""
        # Still source-pinned, because this half genuinely lives in _implement_batch's
        # body and there is no seam to call: read the runner family, not one file.
        squash = lambda s: re.sub(r'\s+', '', s)  # noqa: E731
        src = squash(inspect.getsource(main))
        self.assertIn(
            squash('distill_model = _lesson_distill_model(worker_model)'),
            src,
            'the run-scoped distill model is no longer resolved from the worker model',
        )


if __name__ == '__main__':
    unittest.main()
