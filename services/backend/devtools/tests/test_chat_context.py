"""A chat turn sized for its model's window (`chat_context`): the window every path looks up,
how full it is (the done frame's and the transcript's `context`), the one retry when a server
says the request did not fit, and the context / compress routes on both chat scopes.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_chat_context
"""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.utils import timezone
from ninja.errors import HttpError

from llm_core.providers.vendor_tools import RoundResult

from .. import (
    api,
    chat_compress,
    chat_context,
    chat_detach,
    chat_vendor_rounds,
    provider_models,
    subscription_llm,
)
from ..api import core_chat
from ..models import DevToolsConversation, DevToolsMessage
from .test_chat_usage_rounds import _Round, _usage
from .test_chat_vendor_rounds import _Base

BIG = 'x' * 4_000
_MODEL = 'claude-sonnet-5-5'
KIMI = 'openrouter/moonshotai/kimi-k2'


class _Turn(_Base):
    def setUp(self):
        super().setUp()
        self.project.provider_pin = ''
        self.project.save(update_fields=['provider_pin'])
        self.sent = []
        fake = patch.object(core_chat, '_summarise', return_value='- the summary')
        fake.start()
        self.addCleanup(fake.stop)

    def history(self, n, landing=False, owner=None):
        self.conv = DevToolsConversation.objects.create(
            owner=owner or self.user,
            project=None if landing else self.project,
            workspace=self.project.workspace,
            model=_MODEL,
        )
        at = timezone.now() - timedelta(days=1)
        for i in range(n):
            for role in ('user', 'assistant'):
                at += timedelta(seconds=1)
                DevToolsMessage.objects.create(
                    conversation=self.conv, role=role, content=f'{role} {i} {BIG}', timestamp=at
                )
        return self.conv

    def anthropic(self, *answers, body=None):
        """A turn on the Anthropic path; each answer is a reply round, or an exception."""
        queue = list(answers)

        def stream(**kw):
            self.sent.append([dict(m) for m in kw['messages']])
            got = queue.pop(0)
            if isinstance(got, Exception):
                raise got
            return got

        messages = SimpleNamespace(stream=stream)
        with (
            patch('devtools.api._resolve_anthropic_key', return_value='test-key'),
            patch(
                'llm_core.vendor_http.anthropic_client',
                return_value=SimpleNamespace(messages=messages),
            ),
        ):
            res = self._post({'message': 'next', 'model': _MODEL, **(body or {})})
        self.assertEqual(res.status_code, 200)
        self.frames = self._frames(res)
        return self.frames[-1]


def _reply(text='done', read=0, write=0, inp=10):
    return _Round(
        [SimpleNamespace(type='text', text=text)], text, 'end_turn', _usage(inp, 3, read, write)
    )


class TheWindowEveryPathLooksUp(_Turn):
    def test_the_anthropic_path_builds_against_its_models_window(self):
        with patch.object(api, '_build_messages_list', wraps=api._build_messages_list) as built:
            done = self.anthropic(_reply())
        self.assertEqual(built.call_args.kwargs['window'], 1_000_000)
        self.assertEqual(done['context']['window'], 1_000_000)
        # On a 1M window the history cap binds first: instructions + tools + HISTORY_MAX,
        # well short of the window less its reserve (750k).
        from llm_core import budget

        self.assertGreater(done['context']['threshold'], budget.HISTORY_MAX)
        self.assertLess(done['context']['threshold'], 750_000)

    def test_a_gateway_model_has_the_window_its_listing_gives(self):
        listed = {'models': [{'id': 'moonshotai/kimi-k2', 'context': 262_144}], 'source': 'live'}
        with patch.object(provider_models, 'listing', return_value=listed) as listing:
            self.assertEqual(chat_vendor_rounds.vendor_window(self.project, KIMI), 262_144)
        listing.assert_called_once_with('openrouter')
        self.assertIsNone(chat_vendor_rounds.vendor_window(self.project, 'openrouter/no/such'))

    def test_a_claude_model_on_the_subscription_has_the_catalogs_window(self):
        self.assertEqual(chat_vendor_rounds.vendor_window(self.project, 'claude-sonnet-5-5'), 1_000_000)  # fmt: skip

    def test_the_vendor_loop_is_handed_the_same_window(self):
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        self._add_openai_key()
        final = RoundResult('42.', [], 'end_turn', 'gpt-6.1-terra', 700, 9, cache_read=50)
        with (
            patch('llm_core.providers.vendor_tools.tool_round', return_value=final),
            patch.object(
                chat_vendor_rounds, 'run_rounds', wraps=chat_vendor_rounds.run_rounds
            ) as rounds,
        ):
            res = self._post({'message': 'q', 'model': 'gpt-6.1-terra'})
        done = self._frames(res)[-1]
        self.assertEqual(rounds.call_args.kwargs['window'], 1_050_000)
        self.assertEqual(done['context']['window'], 1_050_000)
        row = DevToolsMessage.objects.get(id=done['message_id'])
        self.assertEqual(row.context_tokens, 750)


class TheDoneFrame(_Turn):
    def test_context_is_the_last_key_and_counts_what_the_first_round_was_sent(self):
        tool = SimpleNamespace(type='tool_use', id='t1', name='read_file', input={'path': 'a.py'})
        first = _Round([tool], '', 'tool_use', _usage(100, 5, 0, 900))
        with patch.object(api, '_execute_tool', return_value='file body'):
            done = self.anthropic(first, _reply('the answer', read=900, inp=40))
        self.assertEqual(list(done)[-1], 'context')
        row = DevToolsMessage.objects.get(id=done['message_id'])
        self.assertEqual(row.context_tokens, 1_000)  # not the 940 that carried the file body
        self.assertEqual(done['context']['used'], 1_000 + len('the answer') // 4)
        self.assertEqual(done['context']['model_label'], 'Sonnet 5.5')
        self.assertEqual(
            {k: done['context'][k] for k in ('model', 'compressed', 'compressed_pending')},
            {'model': _MODEL, 'compressed': False, 'compressed_pending': False},
        )

    def test_a_context_that_cannot_be_worked_out_still_ends_the_turn(self):
        with (
            patch.object(chat_context, 'context', side_effect=RuntimeError('down')),
            self.assertLogs('varic.devtools', level='ERROR'),
        ):
            done = self.anthropic(_reply('the answer'))
        self.assertTrue(done['done'])
        self.assertIsNone(done['context'])
        self.assertEqual(DevToolsMessage.objects.get(id=done['message_id']).content, 'the answer')


class TooLongIsSummarisedAndAskedAgain(_Turn):
    def test_a_refusal_for_length_summarises_and_the_retry_answers(self):
        conv = self.history(4)
        too_long = Exception('prompt is too long: 210000 tokens > 200000 maximum')
        done = self.anthropic(too_long, _reply('fits now'), body={'conversation_id': str(conv.id)})
        self.assertTrue(done['compacted'])
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(self.sent[0]), 9)
        self.assertTrue(self.sent[1][0]['content'].startswith(chat_compress.SUMMARY_LEAD))
        self.assertEqual(self.sent[1][-1]['content'], 'next')
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, '- the summary')
        self.assertEqual(conv.messages.last().content, 'fits now')
        self.assertIn({'status': chat_context.COMPRESSING}, self.frames)

    def test_a_second_refusal_ends_the_turn_in_plain_words(self):
        conv = self.history(4)
        too_long = Exception('prompt is too long')
        done = self.anthropic(too_long, too_long, body={'conversation_id': str(conv.id)})
        self.assertEqual(done['error'], chat_compress.TOO_LONG)
        self.assertEqual(conv.messages.last().role, 'error')

    def test_any_other_failure_is_not_retried(self):
        self.anthropic(Exception('upstream broke'))
        self.assertEqual(len(self.sent), 1)

    def test_a_refusal_of_the_answers_budget_is_not_retried(self):
        self.history(4)
        said = (
            "This model's maximum context length is 8192 tokens. However, you requested 9000 "
            'tokens (1000 in the messages, 8000 in the completion).'
        )
        done = self.anthropic(Exception(said), body={'conversation_id': str(self.conv.id)})
        self.assertEqual(len(self.sent), 1)
        self.assertNotEqual(done['error'], chat_compress.TOO_LONG)
        self.conv.refresh_from_db()
        self.assertEqual(self.conv.compact_summary, '')

    def test_too_long_after_this_turns_own_tool_work_ends_without_folding(self):
        conv = self.history(4)
        tool = SimpleNamespace(type='tool_use', id='t1', name='read_file', input={'path': 'a.py'})
        first = _Round([tool], '', 'tool_use', _usage(100, 5, 0, 0))
        with patch.object(api, '_execute_tool', return_value='a huge file'):
            done = self.anthropic(
                first, Exception('prompt is too long'), body={'conversation_id': str(conv.id)}
            )
        self.assertEqual((len(self.sent), done['error']), (2, chat_compress.READING_TOO_LARGE))
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, '')

    def test_a_first_message_too_long_says_so(self):
        done = self.anthropic(Exception('prompt is too long'))
        self.assertEqual((len(self.sent), done['error']), (1, chat_compress.MESSAGE_TOO_LONG))


class AttachmentsCount(_Turn):
    def fit(self, window, attachments):
        self.history(3)
        DevToolsMessage.objects.create(conversation=self.conv, role='user', content='next')
        return chat_context.Fit(self.conv, self.project, window, attachments, '', None)

    def test_an_attachment_too_large_for_the_room_is_refused_not_folded(self):
        fit = self.fit(8_192, [{'type': 'text', 'text': 'y' * 20_000}])
        with self.assertRaises(chat_compress.Overflow) as refused:
            list(fit.prepare(1_000))
        self.assertEqual(refused.exception.message, chat_compress.ATTACHMENT_TOO_LARGE)
        self.conv.refresh_from_db()
        self.assertEqual(self.conv.compact_summary, '')

    def test_instructions_bigger_than_the_window_are_said_before_the_attachment(self):
        fit = self.fit(8_192, [{'type': 'text', 'text': 'y' * 20_000}])
        with self.assertRaises(chat_compress.Overflow) as refused:
            list(fit.prepare(9_000))
        self.assertEqual(refused.exception.message, chat_compress.NO_ROOM_FOR_INSTRUCTIONS)

    def test_a_summary_failing_on_the_retry_says_so_not_too_long(self):
        fit = self.fit(200_000, None)
        fit.overhead = 1_000
        core_chat._summarise.side_effect = RuntimeError('busy')
        with (
            self.assertLogs('varic.devtools', level='WARNING'),
            self.assertRaises(chat_compress.Overflow) as refused,
        ):
            fit.rebuild()
        self.assertEqual(refused.exception.message, chat_compress.NOT_SUMMARISED)

    def test_a_document_is_not_measured_by_its_encoded_bytes(self):
        pdf = {'type': 'document', 'source': {'type': 'base64', 'data': 'J' * 3_000_000}}
        fit = self.fit(200_000, [pdf])
        self.assertEqual(list(fit.prepare(1_000)), [])
        self.assertEqual(fit.attached, chat_context.BLOCK_GUESS)

    def test_an_attachment_counts_beside_the_instructions(self):
        # 32k: room 16,000. ~6,000 of history fits beside 1,000 of instructions, not beside
        # a 10,000 attachment too.
        fit = self.fit(32_000, [{'type': 'text', 'text': 'y' * 40_000}])
        frames = list(fit.prepare(1_000))
        self.assertEqual(frames, [f'data: {json.dumps({"status": chat_context.COMPRESSING})}\n\n'])
        self.assertEqual(fit.overhead, 1_000, 'stored for later turns without the attachment')
        self.assertTrue(fit.compacted)


class Routes(_Turn):
    def url(self, conv, tail):
        if conv.project_id is None:
            return f'/api/devtools/workspaces/{self.project.workspace_id}/conversations/{conv.id}/{tail}/'  # fmt: skip
        return f'/api/devtools/conversations/{conv.id}/{tail}/?project_id={self.project.id}'

    def test_context_for_another_model_says_what_sending_would_do(self):
        for landing in (False, True):
            with self.subTest(landing=landing):
                conv = self.history(20, landing=landing)
                got = self.client.get(self.url(conv, 'context')).json()
                self.assertEqual(got['action'], 'none')
                self.assertEqual(got['context']['window'], 1_000_000)
                with patch.object(chat_vendor_rounds, 'vendor_window', return_value=32_000):
                    got = self.client.get(
                        self.url(conv, 'context')
                        + ('?' if landing else '&')
                        + 'model=endpoint/tiny'
                    ).json()
                self.assertEqual((got['action'], got['context']['threshold']), ('compress', 16_000))
                self.assertEqual(got['context']['model_label'], 'tiny')

    def test_compress_now_then_restore_on_a_bigger_model(self):
        conv = self.history(20)
        with patch.object(chat_vendor_rounds, 'vendor_window', return_value=32_000):
            got = self.client.post(self.url(conv, 'compress')).json()
        self.assertTrue(got['context']['compressed'])
        self.assertTrue(got['context']['compressed_pending'])
        got = self.client.get(self.url(conv, 'context')).json()
        self.assertEqual(got['action'], 'restore')
        self.assertTrue(got['context']['can_compress'])

    def test_compress_on_the_workspace_scope(self):
        conv = self.history(20, landing=True)
        res = self.client.post(self.url(conv, 'compress'))
        self.assertEqual(res.status_code, 200)
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, '- the summary')

    def test_the_workspace_routes_reach_only_the_workspaces_own_chats(self):
        conv = self.history(20)
        ws = f'/api/devtools/workspaces/{self.project.workspace_id}/conversations/{conv.id}'
        self.assertEqual(self.client.get(f'{ws}/context/').status_code, 404)
        self.assertEqual(self.client.post(f'{ws}/compress/').status_code, 404)

    def test_someone_elses_chat(self):
        from django.contrib.auth.models import User

        from ..models import WorkspaceMembership

        other = User.objects.create_user('ctx-other', 'o@t.com', 'pw')
        WorkspaceMembership.objects.create(workspace=self.project.workspace, user=other)
        conv = self.history(20, landing=True, owner=other)
        self.assertEqual(self.client.get(self.url(conv, 'context')).status_code, 404)
        conv.visibility = DevToolsConversation.Visibility.SHARED
        conv.save(update_fields=['visibility'])
        self.assertEqual(self.client.get(self.url(conv, 'context')).status_code, 200)
        self.assertEqual(self.client.post(self.url(conv, 'compress')).status_code, 403)

    def test_why_compress_now_cannot_run(self):
        conv = self.history(20)
        tiny = self.url(conv, 'context') + '&model=endpoint/tiny'
        with patch.object(chat_vendor_rounds, 'vendor_window', return_value=32_000):
            self.assertIsNone(self.client.get(tiny).json()['context']['compress_block'])
            self.client.post(self.url(conv, 'compress'))
            got = self.client.get(tiny).json()['context']
        self.assertEqual((got['can_compress'], got['compress_block']), (False, 'minimal'))
        short = self.client.get(self.url(self.history(1), 'context')).json()['context']
        self.assertEqual((short['can_compress'], short['compress_block']), (False, 'short'))

    def test_instructions_filling_the_room_is_minimal_not_short(self):
        conv = self.history(1)
        plan = chat_compress.Plan(conv, 8_192, 4_400)
        self.assertEqual(chat_context._block(plan, 5_000), 'minimal')
        self.assertEqual(chat_context._block(plan, 4_500 - 1_000), 'short')

    def test_a_summary_that_fails_is_a_409_never_a_400(self):
        conv = self.history(20)
        core_chat._summarise.side_effect = RuntimeError('busy')
        with (
            patch.object(chat_vendor_rounds, 'vendor_window', return_value=32_000),
            self.assertLogs('varic.devtools', level='ERROR'),
        ):
            res = self.client.post(self.url(conv, 'compress'))
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()['detail'], chat_compress.NOT_SUMMARISED)

    def test_a_closed_workstreams_chat_is_not_compressed(self):
        from ..models import RunSession

        conv = self.history(20)
        conv.stream = RunSession.objects.create(
            owner=self.user, project=self.project, name='Shipped', auto_close=False,
            status=RunSession.Status.CLOSED,
        )  # fmt: skip
        conv.save(update_fields=['stream'])
        res = self.client.post(self.url(conv, 'compress'))
        self.assertEqual(res.status_code, 409)
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, '')

    def test_compress_now_holds_the_chat(self):
        conv = self.history(20)
        with chat_detach.claim(conv.id):
            res = self.client.post(self.url(conv, 'compress'))
            self.assertEqual(
                (res.status_code, res.json()['detail']), (409, chat_detach.COMPRESSING)
            )
            with self.assertRaises(HttpError):
                chat_detach.arrive(self.user, self.project, conv.id)
        frames = chat_detach._streaming(iter(['a', 'b']), str(conv.id))
        next(frames)
        res = self.client.post(self.url(conv, 'compress'))
        self.assertEqual(res.status_code, 409, 'a reply streaming with its request counts too')
        list(frames)
        self.assertEqual(self.client.post(self.url(conv, 'compress')).status_code, 200)

    def test_too_short_to_compress_is_a_409(self):
        conv = self.history(1)
        res = self.client.post(self.url(conv, 'compress'))
        self.assertEqual(res.status_code, 409)
        self.assertNotIn('token', res.json()['detail'].lower())

    def test_the_transcript_carries_its_context(self):
        conv = self.history(2)
        got = self.client.get(
            f'/api/devtools/conversations/{conv.id}/messages/?project_id={self.project.id}'
        ).json()
        self.assertEqual(got['context']['model'], _MODEL)
        self.assertFalse(got['context']['can_compress'])

    def test_a_context_that_cannot_be_worked_out_still_opens_the_chat(self):
        conv = self.history(2)
        with (
            patch.object(chat_context, 'resolve', side_effect=RuntimeError('down')),
            self.assertLogs('varic.devtools', level='ERROR'),
        ):
            got = self.client.get(
                f'/api/devtools/conversations/{conv.id}/messages/?project_id={self.project.id}'
            )
            ctx = self.client.get(self.url(conv, 'context'))
        self.assertEqual((got.status_code, got.json()['context']), (200, None))
        self.assertEqual(ctx.json(), {'context': None, 'action': 'none'})


def too_long():
    """What a subscription turn raises when the CLI ends on the API's "Prompt is too long"."""
    from claude_agent_sdk import ResultMessage

    from llm_core.harnesses.claude.result import raise_if_errored

    said = ResultMessage(
        subtype='success',
        duration_ms=1,
        duration_api_ms=1,
        is_error=True,
        num_turns=1,
        session_id='s',
        result='Prompt is too long',
    )
    try:
        raise_if_errored(said, 'invalid_request')
    except Exception as exc:  # noqa: BLE001 -- the CLI's refusal, as the turn's thread sees it
        return subscription_llm._failed(exc, 'tok')


class TheRetryKeepsTheSubscriptionSlot(SimpleTestCase):
    def test_the_slot_is_held_between_the_two_attempts_and_given_back_after(self):
        slot = subscription_llm.reserve()
        seen = []

        def run(messages):
            slot.release()  # what a failed CLI turn does on its way out
            seen.append((messages, slot.keep, slot._held.locked()))
            if len(seen) == 1:
                raise too_long()
            return 'answered'
            yield

        fit = SimpleNamespace(
            measured={},
            messages=['all'],
            conversation=SimpleNamespace(id=1),
            rebuild=lambda: ['short'],
        )
        turn = chat_context.retrying(fit, run, slot)
        self.assertEqual(
            next(turn), f'data: {json.dumps({"status": chat_context.COMPRESSING})}\n\n'
        )
        with self.assertRaises(StopIteration) as ended:
            next(turn)
        self.assertEqual(ended.exception.value, 'answered')
        self.assertEqual(seen, [(['all'], True, False), (['short'], False, True)])
