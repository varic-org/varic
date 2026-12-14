"""Chat and ticket extraction on the Claude subscription, for a project on this computer.

The model's CLI is replaced at the one seam (`ClaudeSession`); everything around it is real:
the routes, the frames, the executor the tools run through, the box jail, the slots, the
credential stamps. What the REAL harness hands a CLI is pinned beside it
(`llm_core/harnesses/claude/tests/test_reader_tools_only.py`) and end to end with a stub
CLI under gunicorn (`infra/scripts/e2e_desktop_backend.py`).

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_subscription_llm
"""

import json
import os
from unittest.mock import patch

from credentials_core import ANTHROPIC, ANTHROPIC_SUBSCRIPTION

from .. import api, local_box, subscription_llm
from ..factories import give_anthropic, mkproject
from ..models import DevToolsConversation, DevToolsMessage, Project
from ..subscription_harness import CLI, KEY, MODEL, OAUTH, FakeSession, _OnTheSubscription, frames


class AChatTurn(_OnTheSubscription):
    def test_the_frames_are_status_then_one_delta_a_round_then_done_and_the_row_is_kept(self):
        answer = 'notes.txt holds your uncommitted edit, and nothing else of note.'

        def script(s):
            s.read = s.sources.call('read_file', {'path': 'notes.txt'})
            return answer

        FakeSession.script = staticmethod(script)
        named, *got = frames(self.send())
        # A turn on this computer names its chat first, so a Stop before `done` keeps it.
        self.assertEqual(list(named), ['conversation_id'])
        # The answer is ONE frame, never 24-character slices: the app reads a local
        # project's deltas as rounds, and drew each slice as a line of the steps trace.
        self.assertEqual([next(iter(f)) for f in got], ['status', 'delta', 'done'])
        self.assertEqual(got[1], {'delta': answer})
        text = ''.join(f['delta'] for f in got if 'delta' in f)
        self.assertEqual(text, answer)
        done = got[-1]
        self.assertEqual((done['tokens_input'], done['tokens_output']), (120, 30))
        self.assertIsNone(done['cost_usd'])  # the subscription's spend is not priced
        row = DevToolsMessage.objects.get(pk=done['message_id'])
        self.assertEqual((row.content, row.cost_usd, row.model_used), (text, None, MODEL))
        # The tool ran through the backend's reader: the folder as it is, uncommitted edit in.
        (session,) = FakeSession.made
        self.assertEqual(session.read, ('edited, not committed\n', False))
        self.assertTrue(session.closed)
        self.assertFalse(session.ended)  # a turn that answered is closed, not killed
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)

    def test_each_round_is_its_own_delta_and_joined_they_are_the_stored_answer(self):
        FakeSession.script = staticmethod(lambda s: 'I will read it.\n\nIt says hello.')
        got = frames(self.send())
        self.assertEqual(
            [f['delta'] for f in got if 'delta' in f], ['I will read it.', '\n\nIt says hello.']
        )
        row = DevToolsMessage.objects.get(pk=got[-1]['message_id'])
        self.assertEqual(row.content, 'I will read it.\n\nIt says hello.')

    def test_a_replayed_answer_reaches_a_local_project_as_one_delta_too(self):
        # The API-key and vendor loops replay their buffered answer in slices (the hosted
        # wire). For a project here each run of slices is one frame; nothing else moves.
        def frame(body):
            return f'data: {json.dumps(body)}\n\n'

        replay = [
            frame({'status': 'Reading notes.txt...'}),
            frame({'delta': 'notes.txt holds your unc'}),
            frame({'delta': 'ommitted edit.'}),
            frame({'done': True}),
        ]
        self.assertEqual(
            list(api._round_deltas(f for f in replay)),
            [replay[0], frame({'delta': 'notes.txt holds your uncommitted edit.'}), replay[3]],
        )
        self.assertEqual(
            list(api._round_deltas(f for f in replay[1:3])),
            [frame({'delta': 'notes.txt holds your uncommitted edit.'})],
        )

    def test_the_cli_is_given_no_tools_of_its_own_an_empty_folder_and_the_stored_token(self):
        frames(self.send())
        (session,) = FakeSession.made
        kw = session.kwargs
        self.assertEqual(kw['tools'], [])
        offered = [t['name'] for t in kw['sources'].tools()]
        # The backend's own chat tools and the web's, by the names the vendor path offers.
        self.assertEqual(
            offered, [d['name'] for d in api.CHAT_TOOL_DEFINITIONS] + ['web_search', 'web_fetch']
        )
        self.assertEqual(offered[:2], ['read_file', 'grep_code'])
        self.assertEqual(session.cwd_entries, [])
        self.assertNotIn(str(self.repo), kw['project_root'])
        self.assertFalse(os.path.exists(kw['project_root']))  # and removed afterwards
        token = kw['oauth_token']
        self.assertEqual((str(token), token.cli_path), (OAUTH, CLI))
        self.assertTrue(token.config_dir and not os.path.exists(token.config_dir))
        self.assertNotIn(str(self.repo), token.config_dir)

    def test_a_path_outside_the_folder_is_refused_by_the_box_jail(self):
        def script(s):
            s.outside = s.sources.call('read_file', {'path': '../home/secret.txt'})
            s.absolute = s.sources.call('read_file', {'path': '/etc/hosts'})
            return 'no'

        secret = os.path.join(self.tmp, 'home', 'secret.txt')
        with open(secret, 'w') as fh:
            fh.write('PRIVATE-KEY-MATERIAL')
        FakeSession.script = staticmethod(script)
        got = frames(self.send())
        (session,) = FakeSession.made
        for text, _is_error in (session.outside, session.absolute):
            self.assertNotIn('PRIVATE-KEY-MATERIAL', text)
            self.assertNotIn('localhost', text)
            self.assertRegex(text.lower(), r'outside|not found|jail|invalid|cannot')
        self.assertNotIn('PRIVATE-KEY-MATERIAL', json.dumps(got))

    def test_the_history_reaches_the_cli_as_one_prompt(self):
        first = frames(self.send('first question'))[-1]
        frames(self.send('second question', conversation_id=first['conversation_id']))
        self.assertEqual(
            FakeSession.made[1].prompt,
            'User: first question\n\nAssistant: the answer\n\nUser: second question',
        )


class WhatItRefuses(_OnTheSubscription):
    def kept(self):
        """What a reload of the one conversation shows: `(role, content)` in order."""
        (conversation,) = DevToolsConversation.objects.all()
        res = self.client.get(
            f'/api/devtools/conversations/{conversation.id}/messages/?project_id={self.project.id}'
        )
        return [(m['role'], m['content']) for m in res.json()['messages']]

    def test_a_third_turn_is_refused_above_the_stream_and_what_was_asked_is_kept(self):
        held = [subscription_llm.reserve(), subscription_llm.reserve()]
        try:
            res = self.send('Where is the total?')
            self.assertEqual(res.status_code, 429)
            self.assertEqual(res.json()['detail'], subscription_llm.BUSY)
            self.assertEqual(
                self.kept(), [('user', 'Where is the total?'), ('error', subscription_llm.BUSY)]
            )
            self.assertEqual(FakeSession.made, [])
        finally:
            for slot in held:
                slot.release()
        # Sent again in the same chat: Retry answers the kept message (R137), and the failure
        # is not part of what the model is told.
        conversation = DevToolsConversation.objects.get()
        got = frames(self.send('Where is the total?', conversation_id=str(conversation.id)))
        self.assertEqual(got[-1]['done'], True)
        self.assertNotIn(subscription_llm.BUSY, FakeSession.made[0].prompt)
        self.assertEqual([role for role, _ in self.kept()], ['user', 'error', 'assistant'])

    def test_no_token_is_a_refusal_never_an_api_key_the_project_did_not_choose(self):
        from ..credresolve import clear_one_secret

        clear_one_secret(self.project, ANTHROPIC, ANTHROPIC_SUBSCRIPTION)
        give_anthropic(self.project, KEY, validated=True)
        with patch('llm_core.vendor_http.anthropic_client') as client:
            res = self.send('Where is the total?')
        self.assertEqual((res.status_code, res.json()['detail']),
                         (400, subscription_llm.NOT_CONNECTED))  # fmt: skip
        client.assert_not_called()
        self.assertEqual(
            self.kept(),
            [('user', 'Where is the total?'), ('error', subscription_llm.NOT_CONNECTED)],
        )

    def test_no_cli_on_this_computer_is_said_and_kept(self):
        with patch('devtools.subscription_llm.shutil.which', lambda _name: None):
            res = self.send('Where is the total?')
        self.assertEqual((res.status_code, res.json()['detail']), (400, subscription_llm.NO_CLI))
        self.assertEqual(
            self.kept(), [('user', 'Where is the total?'), ('error', subscription_llm.NO_CLI)]
        )

    def test_a_refusal_in_a_chat_that_exists_is_kept_in_that_chat(self):
        first = frames(self.send('One'))[-1]['conversation_id']
        with patch('devtools.subscription_llm.shutil.which', lambda _name: None):
            res = self.send('Two', conversation_id=first)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(
            self.kept(),
            [
                ('user', 'One'),
                ('assistant', 'the answer'),
                ('user', 'Two'),
                ('error', subscription_llm.NO_CLI),
            ],
        )

    def test_a_turn_refused_for_what_it_asks_writes_nothing(self):
        """A mode that does not exist is the request's fault, not the subscription's: a 400
        before any row, with or without a token."""
        from ..credresolve import clear_one_secret

        clear_one_secret(self.project, ANTHROPIC, ANTHROPIC_SUBSCRIPTION)
        self.assertEqual(self.send(mode='no-such-mode').status_code, 400)
        self.assertFalse(DevToolsConversation.objects.exists())

    def test_a_refused_token_is_an_error_frame_and_the_credential_says_so(self):
        from llm_core.harnesses.claude.auth import AUTH_EXPIRED_MESSAGE, AuthExpired

        def script(_s):
            raise AuthExpired(AUTH_EXPIRED_MESSAGE)

        FakeSession.script = staticmethod(script)
        named, *got = frames(self.send())
        self.assertEqual(got, [{'error': AUTH_EXPIRED_MESSAGE, **named}])
        self.assertFalse(DevToolsMessage.objects.filter(role='assistant').exists())
        status = self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/').json()
        self.assertEqual(
            status['last_validation_error'],
            'Claude did not accept this subscription token on the last run. Add a new token.',
        )
        self.assertTrue(FakeSession.made[0].ended)
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)
        # A turn that answers vouches for it again.
        FakeSession.script = staticmethod(lambda s: 'fine')
        frames(self.send())
        status = self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/').json()
        self.assertEqual(status['last_validation_error'], '')
        self.assertTrue(status['anthropic_validated_at'])

    def test_a_failure_never_puts_the_token_on_the_wire_in_the_log_or_in_a_row(self):
        def script(_s):
            raise RuntimeError(f'spawn failed: env CLAUDE_CODE_OAUTH_TOKEN={OAUTH} argv=...')

        FakeSession.script = staticmethod(script)
        with self.assertLogs('varic', level='DEBUG') as logs:
            named, *got = frames(self.send())
        self.assertEqual(got, [{'error': subscription_llm.FAILED, **named}])
        self.assertNotIn(OAUTH, '\n'.join(logs.output))
        self.assertNotIn(OAUTH, json.dumps(list(DevToolsMessage.objects.values()), default=str))

    def test_an_image_is_refused_by_name_before_anything_runs(self):
        blocks = [{'type': 'image', 'source': {'type': 'base64', 'data': 'AAAA'}}]
        with patch('devtools.api._prepare_attachments', return_value=blocks):
            res = self.send()
        self.assertEqual((res.status_code, res.json()['detail']),
                         (400, subscription_llm.ATTACHMENT))  # fmt: skip
        self.assertEqual(self.kept()[-1], ('error', subscription_llm.ATTACHMENT))
        self.assertEqual(FakeSession.made, [])
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)


class TicketExtraction(_OnTheSubscription):
    def test_extraction_runs_on_the_subscription_with_no_tools_at_all(self):
        ticket = {
            'what_to_do': 'Add a hello file.',
            'acceptance_criteria': ['HELLO.txt exists'],
            'prerequisites': [],
            'notes': '',
        }
        conv = frames(self.send('we should add a hello file'))[-1]['conversation_id']
        FakeSession.script = staticmethod(lambda s: json.dumps(ticket))
        res = self.client.post(
            f'/api/devtools/chat/extract-ticket/?project_id={self.project.id}',
            {'conversation_id': conv},
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['what_to_do'], 'Add a hello file.')
        session = FakeSession.made[-1]
        self.assertEqual((session.kwargs['tools'], session.kwargs['sources']), ([], None))
        self.assertIn('we should add a hello file', session.prompt)
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)


class Summaries(_OnTheSubscription):
    """A long chat's compaction and the summary that seeds a workstream are model calls too:
    on the subscription for a project that spends one, never on a key it also has stored."""

    def long_chat(self):
        conv = DevToolsConversation.objects.create(owner=self.project.owner, project=self.project)
        for n in range(5):
            DevToolsMessage.objects.create(conversation=conv, role='user', content=f'q{n} ' + 'x ' * 9000)  # fmt: skip
            DevToolsMessage.objects.create(conversation=conv, role='assistant', content=f'a{n}')
        DevToolsMessage.objects.create(conversation=conv, role='user', content='and now?')
        return conv

    def test_compaction_and_the_workstream_seed_run_on_the_token_not_a_stored_key(self):
        from ..api import core_streams

        give_anthropic(self.project, KEY, validated=True)
        FakeSession.script = staticmethod(lambda s: 'THE SUMMARY')
        conv = self.long_chat()
        with patch('llm_core.vendor_http.anthropic_client') as client:
            sent = api._build_messages_list(conv)
            seed = core_streams._summarize_conversation_for_stream(conv)
        client.assert_not_called()
        conv.refresh_from_db()
        self.assertEqual((conv.compact_summary, seed), ('THE SUMMARY', 'THE SUMMARY'))
        self.assertIn('THE SUMMARY', sent[0]['content'])
        for session in FakeSession.made:
            self.assertEqual((session.kwargs['tools'], session.kwargs['sources']), ([], None))
            self.assertEqual(str(session.kwargs['oauth_token']), OAUTH)
            self.assertTrue(session.closed)
        self.assertEqual(len(FakeSession.made), 2)
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)

    def test_a_summary_that_cannot_run_says_why_in_the_log_and_the_chat_goes_on(self):
        conv = self.long_chat()
        held = [subscription_llm.reserve() for _ in range(subscription_llm.LIMIT)]
        try:
            with self.assertLogs('varic.devtools', level='ERROR') as logs:
                sent = api._build_messages_list(conv)
        finally:
            for slot in held:
                slot.release()
        self.assertIn('Compaction failed', logs.output[0])
        self.assertIn(subscription_llm.BUSY, logs.output[0])
        self.assertEqual(len(sent), 11)  # the whole history, uncompacted
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, '')

    def test_a_turns_own_summary_runs_in_the_slot_the_turn_holds(self):
        FakeSession.script = staticmethod(lambda s: 'THE SUMMARY')
        conv = self.long_chat()
        others = [subscription_llm.reserve() for _ in range(subscription_llm.LIMIT - 1)]
        turn = subscription_llm.reserve()  # every slot is taken now
        wake = turn.interrupt
        try:
            with subscription_llm.lending(turn):
                api._build_messages_list(conv)
            self.assertEqual(self.free_slots(), 0)  # still the turn's, not given back early
            self.assertFalse(turn.keep)
            self.assertEqual((turn.worker, turn.interrupt), (None, wake), 'handed back as lent')
        finally:
            for slot in (*others, turn):
                slot.release()
        conv.refresh_from_db()
        self.assertEqual(conv.compact_summary, 'THE SUMMARY')
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)


class WhoIsNotOnTheSubscription(_OnTheSubscription):
    def test_only_a_claude_model_of_a_subscription_project_that_runs_here(self):
        twin = mkproject(owner=self.project.owner, name='Twin', execution_mode='local')
        keyed = Project.objects.get(
            pk=self.create(name='Keyed', repo_path=str(self.repo), model_access='api_key').json()[
                'id'
            ]
        )
        self.assertTrue(subscription_llm.available(self.project, MODEL))
        self.assertIsNone(subscription_llm.elect(self.project, 'gpt-5.1'))
        for project in (twin, keyed):
            self.assertFalse(subscription_llm.serves(project, MODEL))
            self.assertIsNone(subscription_llm.elect(project, MODEL))

    def test_an_api_key_project_here_is_never_paid_for_by_a_key_in_the_environment(self):
        keyed = Project.objects.get(
            pk=self.create(name='Keyed', repo_path=str(self.repo), model_access='api_key').json()[
                'id'
            ]
        )
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-AMBIENT-not-the-projects'}):
            res = self.send(project=keyed)
            self.assertEqual(res.status_code, 400)
            self.assertEqual(
                res.json()['detail'],
                'No Anthropic API key set for this project. Add one in Settings → AI providers.',
            )
            # The API-key path is as it was: the message is stored, no failure row is.
            self.assertEqual(list(DevToolsMessage.objects.values_list('role', flat=True)), ['user'])
            # Nor for a workflow step.
            from agentbuilder import run_builder

            self.assertIsNone(run_builder._anthropic_key(keyed))
        self.assertEqual(FakeSession.made, [])

    def test_what_still_needs_an_api_key_says_so_in_a_sentence_true_here(self):
        from ninja.errors import HttpError

        with self.assertRaises(HttpError) as refused:
            api._resolve_anthropic_key(self.project)
        said = str(refused.exception)
        self.assertEqual(said, local_box.NEEDS_API_KEY.format(what='This'))
        self.assertIn('keep running on your subscription', said)
        self.assertNotIn('project settings', said)
        step = local_box.needs_api_key(self.project, 'This workflow step', 'old')
        self.assertTrue(
            step.startswith('This workflow step calls Claude with an Anthropic API key')
        )
        # Everywhere else each surface keeps its own sentence.
        twin = mkproject(owner=self.project.owner, name='Twin', execution_mode='local')
        self.assertEqual(local_box.needs_api_key(twin, 'This workflow step', 'old'), 'old')
