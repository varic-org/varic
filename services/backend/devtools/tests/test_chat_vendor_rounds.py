"""P3b route B — cloud chat's vendor branch.

The owned tool loop `api_chat_stream.generate()` has always been Anthropic-only;
`llm_core.providers.vendor_tools.tool_round` speaks the same round to openai and google. This
suite pins the seam between them:

- **Every vendor is served (no switch): the SAME turn contract** — status frame per tool call, narration
  discarded, the final round's text replayed in `_chunk_text` slices, one done frame
  with usage SUMMED across rounds, the cap mirrored round-for-round with the same
  summarise instruction, and a `VendorRefused` arriving as a terminal error frame the
  SSE parser fires on (R268), never a hang.

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_chat_vendor_rounds
"""

import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase

from llm_core import vendor_complete
from llm_core.providers.vendor_tools import RoundResult

# `api` FIRST and in this one statement: api.py imports the split modules at its
# bottom, so importing a sibling ahead of the family head is a circular import.
from .. import api, chat_vendor_rounds, provider_gate  # noqa: F401
from ..factories import mkproject
from ..model_catalog_gen import model_for_tier
from ..models import DevToolsConversation, DevToolsMessage, ProjectCredential


def _tool_result(text='let me look', calls=1, tokens=(100, 10)):
    return RoundResult(
        text,
        [
            {'id': f't{i}', 'name': 'read_file', 'input': {'path': f'file{i}.py'}}
            for i in range(calls)
        ],
        'tool_use',
        'gpt-6.1-terra',
        *tokens,
    )


def _final_result(text='The answer is 42.', tokens=(200, 20)):
    return RoundResult(text, [], 'end_turn', 'gpt-6.1-terra', *tokens)


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('vendor-chat-u', 'v@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        self.client = Client()
        self.client.force_login(self.user)

    def _add_openai_key(self):
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openai': 'sk-oai-test'}
        cred.save()

    def _post(self, body=None):
        # The generator runs when the stream is CONSUMED, so a 200 is drained here,
        # while every caller's patches are still active — never after they exit.
        resp = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=json.dumps(body or {'message': 'what is in file0.py?'}),
            content_type='application/json',
        )
        if resp.status_code == 200:
            resp.consumed_body = b''.join(resp.streaming_content)
        return resp

    @staticmethod
    def _frames(resp):
        raw = resp.consumed_body.decode()
        return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith('data: ')]


class LitVendorTurnTests(_Base):
    """Both keys lit: the same conversation runs through vendor_tools.tool_round."""

    def setUp(self):
        super().setUp()
        self._add_openai_key()

    def test_cached_input_still_counts_as_sent(self):
        """The wire reports cached tokens apart from `input_tokens`; the row is all of them."""
        cached = _final_result()
        cached.cache_read, cached.cache_write = 5000, 400
        with patch('llm_core.providers.vendor_tools.tool_round', side_effect=[cached]):
            frames = self._frames(self._post())
        self.assertEqual(frames[-1]['tokens_input'], 200 + 5000 + 400)

    def test_two_round_conversation_streams_the_same_frames(self):
        rounds = [_tool_result(), _final_result()]
        with (
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        frames = self._frames(resp)

        # Status frame for the tool call, worded by the shared helper.
        statuses = [f['status'] for f in frames if 'status' in f]
        self.assertEqual(statuses, [api._tool_status_text('read_file', {'path': 'file0.py'})])

        # The final round's text arrives as deltas; the tool round's narration does not.
        deltas = ''.join(f['delta'] for f in frames if 'delta' in f)
        self.assertEqual(deltas, 'The answer is 42.')
        self.assertNotIn('let me look', deltas)

        # One done frame, usage SUMMED across both rounds.
        done = frames[-1]
        self.assertTrue(done.get('done'))
        self.assertEqual(done['tokens_input'], 300)
        self.assertEqual(done['tokens_output'], 30)
        # The send named no model: the project default, its cheap tier.
        self.assertEqual(done['model_used'], model_for_tier('cheap', 'openai'))

        # The assistant row records the answer, on the vendor model.
        msg = DevToolsMessage.objects.get(role=DevToolsMessage.Role.ASSISTANT)
        self.assertEqual(msg.content, 'The answer is 42.')
        self.assertEqual(msg.model_used, model_for_tier('cheap', 'openai'))

        # The round ran on the pin's provider with the project's own key, the
        # default (Claude) model swapped for the pin's mid tier.
        provider, model, key = round_.call_args_list[0].args[:3]
        self.assertEqual(provider, 'openai')
        self.assertEqual(model, model_for_tier('cheap', 'openai'))
        self.assertEqual(key, 'sk-oai-test')

        # Round 2 saw the tool result appended in the canonical shape.
        messages = round_.call_args_list[1].args[3]
        self.assertEqual(messages[-1]['content'][0]['type'], 'tool_result')
        self.assertEqual(messages[-1]['content'][0]['tool_use_id'], 't0')
        self.assertEqual(messages[-2]['role'], 'assistant')

    def test_a_tool_call_under_a_foreign_stop_reason_is_still_executed(self):
        """D1. A server that hands back a real `tool_use` block under `"stop_reason":
        "stop"` — the OpenAI spelling many proxies pass through — used to end the turn
        here with nothing read, and persist a confident answer about a repository nobody
        opened. The other three loops always branched on the calls; this one now does."""
        foreign = RoundResult(
            'let me look',
            [{'id': 't0', 'name': 'read_file', 'input': {'path': 'file0.py'}}],
            'stop',
            'gpt-6.1-terra',
            100,
            10,
        )
        rounds = [foreign, _final_result()]
        with (
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_,
            patch.object(api, '_execute_tool', return_value='print(1)') as execute,
        ):
            resp = self._post()
        frames = self._frames(resp)
        self.assertEqual(round_.call_count, 2, 'the turn ended on the stop reason')
        self.assertEqual(execute.call_count, 1)
        self.assertIn({'delta': 'The answer is 42.'}, frames)

    def test_a_model_of_the_pins_provider_is_kept(self):
        with (
            patch(
                'llm_core.providers.vendor_tools.tool_round', side_effect=[_final_result()]
            ) as round_,
        ):
            resp = self._post({'message': 'hi', 'model': 'gpt-6-luna'})
        self.assertEqual(resp.status_code, 200)
        self._frames(resp)
        self.assertEqual(round_.call_args.args[1], 'gpt-6-luna')

    def test_cap_reached_triggers_the_summarise_turn(self):
        # Cap 1, one tool call per round: round 1 spends the budget, round 2 trips the
        # cap — its tools still execute, then ONE summarise round ends the turn. The tool
        # ANSWERS: this project has no box, and a no-box sentence is not counted
        # (`chat_budget`) — that is test_chat_budget's case.
        rounds = [_tool_result(), _tool_result(), _final_result('Ran out of searches.')]
        with (
            patch.object(api, '_TOOL_CALL_CAP', 1),
            patch.object(api, '_execute_tool', return_value='app/pricing.py:1: x = 1'),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        frames = self._frames(resp)
        self.assertEqual(round_.call_count, 3)
        # The summarise round was fed the same instruction generate() sends at the cap.
        cap_messages = round_.call_args_list[2].args[3]
        cap_texts = [
            b['text']
            for m in cap_messages
            if not isinstance(m['content'], str)
            for b in m['content']
            if b.get('type') == 'text'
        ]
        self.assertTrue(
            any('maximum number of tool calls' in t for t in cap_texts),
            f'no cap-summarise instruction in {cap_texts!r}',
        )
        deltas = ''.join(f['delta'] for f in frames if 'delta' in f)
        self.assertEqual(deltas, 'Ran out of searches.')
        self.assertTrue(frames[-1].get('done'))

    def test_under_the_cap_no_summarise_instruction_is_sent(self):
        # The mirror's off-by-one guard: at cap 2, a single-call round 1 must NOT trip
        # the cap on round 2 — no summarise instruction anywhere in the transcript.
        rounds = [_tool_result(), _final_result()]
        with (
            patch.object(api, '_TOOL_CALL_CAP', 2),
            patch('llm_core.providers.vendor_tools.tool_round', side_effect=rounds) as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        self._frames(resp)
        self.assertEqual(round_.call_count, 2)
        for call in round_.call_args_list:
            for m in call.args[3]:
                if isinstance(m['content'], str):
                    self.assertNotIn('maximum number of tool calls', m['content'])
                else:
                    for b in m['content']:
                        self.assertNotIn('maximum number of tool calls', b.get('text', ''))

    def test_vendor_refused_mid_stream_is_a_terminal_error_frame(self):
        refusal = vendor_complete.VendorRefused(
            'openai', 'OpenAI is rate-limiting this key — retry shortly.'
        )
        with (
            patch(
                'llm_core.providers.vendor_tools.tool_round', side_effect=[_tool_result(), refusal]
            ),
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 200)
        frames = self._frames(resp)
        # R268: the stream TERMINATES with a frame the parser delivers, carrying the
        # named reason — never a hang, never a raw body.
        self.assertEqual(frames[-1]['error'], 'OpenAI is rate-limiting this key — retry shortly.')
        self.assertNotIn('done', frames[-1])

    def test_missing_vendor_key_is_a_pre_stream_400(self):
        # Same discipline as _resolve_anthropic_key: no credential, no stream.
        ProjectCredential.objects.all().delete()
        with (
            patch('llm_core.providers.vendor_tools.tool_round') as round_,
        ):
            resp = self._post()
        self.assertEqual(resp.status_code, 400)
        self.assertIn('OpenAI', resp.json().get('detail', ''))
        round_.assert_not_called()


class UnpinnedModelChoiceTests(_Base):
    """D5 — the picked MODEL decides which vendor serves the turn, pin or no pin.

    The split this closes: `vendor_provider` used to read `provider_pin`, so an
    UNPINNED cloud project that picked a GPT row got the by-name refusal at
    `_assert_chat_model` while the identical pick ran on the desktop, which has always
    resolved the serving provider from the model (`chat_vendor_loop.vendor_loop_serves`).
    Same product, two answers, decided by where the project happens to live.

    The refusals that must SURVIVE are the other half of this class: no credential for
    the elected vendor is still a loud 400, and a model nothing can serve is still
    refused by name."""

    def setUp(self):
        super().setUp()
        self.project.provider_pin = ''
        self.project.save(update_fields=['provider_pin'])

    def test_an_unpinned_project_on_a_gpt_model_reaches_the_vendor_loop(self):
        self._add_openai_key()
        with (
            patch(
                'llm_core.providers.vendor_tools.tool_round', side_effect=[_final_result()]
            ) as round_,
        ):
            resp = self._post({'message': 'hi', 'model': 'gpt-6-luna'})
        self.assertEqual(resp.status_code, 200)
        deltas = ''.join(f['delta'] for f in self._frames(resp) if 'delta' in f)
        self.assertEqual(deltas, 'The answer is 42.')
        # The vendor the MODEL names, the model the user PICKED, the project's own key.
        provider, model, key = round_.call_args.args[:3]
        self.assertEqual((provider, model, key), ('openai', 'gpt-6-luna', 'sk-oai-test'))
        self.assertEqual(
            DevToolsMessage.objects.get(role=DevToolsMessage.Role.ASSISTANT).model_used,
            'gpt-6-luna',
        )

    def test_no_credential_for_the_elected_vendor_is_still_a_loud_400(self):
        """The refusal that must NOT soften. Electing the vendor from the model must
        never become a silent fall back to Anthropic — that would spend the platform's
        metered credential on a turn the user pointed somewhere else."""
        ProjectCredential.objects.all().delete()
        with (
            patch('llm_core.providers.vendor_tools.tool_round') as round_,
            patch('devtools.api._resolve_anthropic_key') as anthropic_key,
        ):
            resp = self._post({'message': 'hi', 'model': 'gpt-6-luna'})
        self.assertEqual(resp.status_code, 400, resp.content[:300])
        self.assertIn('OpenAI', resp.json().get('detail', ''))
        round_.assert_not_called()
        anthropic_key.assert_not_called()
        self.assertEqual(DevToolsConversation.objects.count(), 0)

    def test_a_claude_model_on_an_unpinned_project_never_acquires_a_vendor(self):
        """The other direction, and the one a model-first rule could get wrong: an
        Anthropic row stays on the Anthropic path."""
        self.assertEqual(chat_vendor_rounds.vendor_provider(self.project, 'claude-sonnet-5-5'), '')
        # A BYO id the catalog cannot attribute has no vendor to name either.
        self.assertEqual(chat_vendor_rounds.vendor_provider(self.project, 'some-byo-id'), '')


class PinnedFallbackTests(_Base):
    """The pin's two remaining words — the cases where the MODEL has not answered."""

    def test_an_anthropic_model_on_a_pinned_project_runs_on_the_pin(self):
        """`provider_gate` forbids this project from spending Anthropic at all, so
        'anthropic' is not an answer the turn may act on: the pinned vendor serves it,
        at the same tier. Unchanged behaviour, and the reason the pin did not simply
        stop being read."""
        self.assertEqual(
            chat_vendor_rounds.vendor_provider(self.project, 'claude-haiku-5-5'),
            'openai',
        )

    def test_an_uncataloged_id_on_a_pinned_project_runs_on_the_pin(self):
        self.assertEqual(chat_vendor_rounds.vendor_provider(self.project, 'some-byo-id'), 'openai')

    def test_a_pinned_project_follows_the_model_to_another_lit_vendor(self):
        """Not the pin — the same pick runs on Google on the desktop, and a substitution
        the user did not ask for is the D5 shape one layer in. The credential for that
        vendor is still its own loud 400 (`vendor_api_key`)."""
        self.assertEqual(
            chat_vendor_rounds.vendor_provider(self.project, 'gemini-4-hydrogen'), 'google'
        )
