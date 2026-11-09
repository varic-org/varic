"""Chat modes v1, CLOUD plane — what a turn LEAVES BEHIND (§4/§5).

Two halves of one story. On the way out, the done frame's artifacts: a plan turn materializes
a row and a frame, an ask turn writes nothing at all (§4 — the transcript IS the state, and a
row here would be the parking the design refuses), and a turn that does both is resolved for
the plan.

On the way back in, the fold: a later turn must read the plan the human BLESSED, not the
draft still sitting in the transcript, and an ask that was answered — or walked past — must
read as settled or the model re-asks it. Fold-time only; the persisted message is untouched,
which is what makes Restore free.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_modes_artifact
"""

import unittest
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from .. import plans as plans_mod
from ..api import (
    QUESTIONS_FOLD_HEADER,
    UNANSWERED_FOLD_NOTE,
    _apply_plan_fold,
    _artifacts_from_turn,
    _plan_miss,
)
from ..factories import mkproject
from ..harness.chat_modes import PLAN_TEXT, QUESTIONS_TEXT, _conv, _msg
from ..models import DevToolsMessage, DevToolsPlan


# ──────────────────── §5: the done frame's artifacts ─────────────────────────
class DoneFrameArtifactsTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)

    def _run(self, text):
        msg = _msg(self.conversation, DevToolsMessage.Role.ASSISTANT, text)
        return _artifacts_from_turn(self.project, self.conversation, str(msg.id), text)

    def test_a_plan_turn_materializes_a_row_and_a_frame(self):
        plan_frame, questions = self._run(PLAN_TEXT)
        self.assertIsNone(questions)
        self.assertEqual(plan_frame['title'], 'Make it work')
        self.assertEqual(plan_frame['revision'], 1)
        self.assertFalse(plan_frame['degraded'])
        row = DevToolsPlan.objects.get(message_id=plan_frame['plan_id'])
        self.assertNotIn('varic-plan', row.content)
        self.assertIn('## Current state', row.content)

    def test_a_questions_turn_writes_nothing(self):
        """§4: an ask has no store, no endpoint and no parked state — the transcript IS the
        state. A row here would be the parking the design refuses."""
        plan_frame, questions = self._run(QUESTIONS_TEXT)
        self.assertIsNone(plan_frame)
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]['id'], 'q1')
        self.assertEqual(DevToolsPlan.objects.count(), 0)

    def test_both_present_means_the_plan_wins(self):
        """A turn that both asks and plans is incoherent — it claims the plan needed an
        answer it did not wait for. The plan is the thing the user can act on."""
        plan_frame, questions = self._run(f'{QUESTIONS_TEXT}\n\n{PLAN_TEXT}')
        self.assertIsNotNone(plan_frame)
        self.assertIsNone(questions)

    def test_neither_is_not_a_failure(self):
        """R6: a malformed or absent fence renders as ordinary prose, never as dead UI."""
        plan_frame, questions = self._run('Here is a thought, with no fences at all.')
        self.assertIsNone(plan_frame)
        self.assertIsNone(questions)
        self.assertEqual(DevToolsPlan.objects.count(), 0)

    def test_a_plan_without_its_block_still_becomes_a_plan(self):
        """Qwen3.6 wrote the whole plan and left the block off, twice: no document. The
        sections make it a plan; the block is added to the message so reload sees it."""
        bare = '# Login Plan\n\n' + PLAN_TEXT.split('```varic-plan')[0].rstrip()
        msg = _msg(self.conversation, DevToolsMessage.Role.ASSISTANT, bare)
        plan_frame, _ = _artifacts_from_turn(self.project, self.conversation, str(msg.id), bare)
        self.assertEqual(plan_frame['title'], 'Login Plan')
        self.assertIn('## Approach', DevToolsPlan.objects.get().content)
        msg.refresh_from_db()
        self.assertIn('```varic-plan', msg.content)

    def test_prose_with_a_heading_is_not_taken_for_a_plan(self):
        plan_frame, _ = self._run('# Notes\n\n## Goal\nJust thinking aloud.')
        self.assertIsNone(plan_frame)
        self.assertEqual(DevToolsPlan.objects.count(), 0)

    def test_the_frame_keys_are_appended_last_and_are_mutually_exclusive(self):
        """The done frame's pre-existing keys keep their position and value — a client that
        has never heard of plans reads a byte-identical frame."""
        base = {'done': True, 'message_id': 'm', 'cost_usd': None}
        for text, key in ((PLAN_TEXT, 'plan'), (QUESTIONS_TEXT, 'questions')):
            with self.subTest(key=key):
                frame = dict(base)
                plan_frame, questions = self._run(text)
                if plan_frame is not None:
                    frame['plan'] = plan_frame
                elif questions is not None:
                    frame['questions'] = questions
                self.assertEqual(list(frame)[:3], ['done', 'message_id', 'cost_usd'])
                self.assertEqual(list(frame)[3], key)
                self.assertNotIn('plan' if key == 'questions' else 'questions', frame)


# ───────────── R287: a plan turn with no card says why (shape_miss) ─────────────
class PlanShapeMissTest(TestCase):
    setUp = DoneFrameArtifactsTest.setUp
    _run = DoneFrameArtifactsTest._run

    def _miss(self, text):
        return _plan_miss(text, *self._run(text))

    def test_prose_names_the_parsers_reason(self):
        self.assertEqual(self._miss('Here is a thought, with no fences at all.'), 'absent')
        self.assertEqual(self._miss('Plan:\n\n```varic-plan\n{not json\n```\n'), 'bad_json')

    def test_a_plan_or_an_ask_is_not_a_miss(self):
        for text in (PLAN_TEXT, QUESTIONS_TEXT, '# Login Plan\n\n' + PLAN_TEXT.split('```')[0]):
            with self.subTest(text=text[:20]):
                self.assertEqual(self._miss(text), '')

    def test_a_failed_plan_write_is_not_a_miss(self):
        bare = '# Login Plan\n\n' + PLAN_TEXT.split('```')[0]
        for text in (PLAN_TEXT, bare):
            with self.subTest(text=text[:20]):
                with patch.object(plans_mod, 'create_plan', side_effect=RuntimeError('disk')):
                    self.assertEqual(self._miss(text), '')


# ─────────────────────── §5: the fold sees the edits ─────────────────────────
class PlanFoldTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('maintainer', 'f@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.conversation = _conv(self.project, self.user)

    def test_a_later_turn_reads_the_edited_plan_not_the_draft(self):
        """The transcript still holds the draft the model first wrote. Two conflicting plans
        in one context is the documented 'bigger context hurts' failure, and the model has
        no way to know which one the human blessed — so the fold SUBSTITUTES."""
        msg = _msg(self.conversation, DevToolsMessage.Role.ASSISTANT, 'draft bytes')
        plans_mod.create_plan(
            self.project,
            self.conversation,
            message_id=str(msg.id),
            title='T',
            content='draft bytes',
        )
        plans_mod.write_plan(
            self.project, str(msg.id), 'the blessed bytes', base_revision=1, user=self.user
        )
        msgs = [
            {'role': 'user', 'content': 'plan it'},
            {'role': 'assistant', 'content': 'draft bytes'},
            {'role': 'user', 'content': 'now continue'},
        ]
        _apply_plan_fold(msgs, self.project, self.conversation)
        self.assertEqual(msgs[1]['content'], 'the blessed bytes')
        # Fold-time only: the persisted message is untouched, which is what makes Restore free.
        msg.refresh_from_db()
        self.assertEqual(msg.content, 'draft bytes')

    def test_a_conversation_with_no_plans_folds_byte_identically(self):
        msgs = [{'role': 'user', 'content': 'hello'}, {'role': 'assistant', 'content': 'hi'}]
        before = [dict(m) for m in msgs]
        _apply_plan_fold(msgs, self.project, self.conversation)
        self.assertEqual(msgs, before)

    def test_an_answered_ask_is_marked_settled_so_the_model_cannot_re_ask(self):
        """The refold is stateless — the ONLY thing stopping a re-ask is what the transcript
        says. Raw JSON that still looks unanswered is a re-ask waiting to happen."""
        answers = '```varic-answers\n{"answers": [{"id": "q1", "option": "a"}]}\n```'
        msgs = [
            {'role': 'assistant', 'content': QUESTIONS_TEXT},
            {'role': 'user', 'content': answers},
        ]
        _apply_plan_fold(msgs, self.project, self.conversation)
        self.assertIn(QUESTIONS_FOLD_HEADER, msgs[0]['content'])
        self.assertNotIn('varic-questions', msgs[0]['content'])
        self.assertIn('do NOT ask them again', msgs[1]['content'])
        self.assertIn('This one', msgs[1]['content'])

    def test_the_turn_after_an_answered_or_skipped_ask_is_not_offered_the_ask(self):
        """A sentence saying "do not re-ask" is one a model can ignore; the turn that follows an
        ask carries no way to ask at all."""
        from ..api import _append_mode_tail

        answers = '```varic-answers\n{"answers": [{"id": "q1", "skip": true}]}\n```'
        for reply in (answers, 'never mind, just do it'):
            msgs = [
                {'role': 'assistant', 'content': QUESTIONS_TEXT},
                {'role': 'user', 'content': reply},
            ]
            _apply_plan_fold(msgs, self.project, self.conversation)
            _append_mode_tail(msgs, 'plan')
            self.assertNotIn('varic-questions', msgs[1]['content'])
            self.assertIn('write the plan now', msgs[1]['content'])
            self.assertIn('## Assumptions (unconfirmed)', msgs[1]['content'])
        fresh = [{'role': 'user', 'content': 'plan it'}]
        _append_mode_tail(fresh, 'plan')
        self.assertIn('varic-questions', fresh[0]['content'])

    def test_walking_past_an_ask_is_a_skip_and_still_settles_it(self):
        """§4 makes typing past an ask legal. Re-asking what someone walked away from is the
        same defect as re-asking what they answered."""
        msgs = [
            {'role': 'assistant', 'content': QUESTIONS_TEXT},
            {'role': 'user', 'content': 'never mind, just do it'},
        ]
        _apply_plan_fold(msgs, self.project, self.conversation)
        self.assertIn(UNANSWERED_FOLD_NOTE, msgs[1]['content'])

    def test_the_fold_never_kills_a_turn(self):
        """A DB or parse failure degrades the fold; losing a chat turn because a document
        would not read is not a trade this makes."""
        msgs = [{'role': 'user', 'content': 'hi'}]
        with patch.object(plans_mod, 'plan_substitutions', side_effect=RuntimeError('boom')):
            _apply_plan_fold(msgs, self.project, self.conversation)
        self.assertEqual(msgs, [{'role': 'user', 'content': 'hi'}])


if __name__ == '__main__':
    unittest.main()
