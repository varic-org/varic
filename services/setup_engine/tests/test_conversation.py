"""Setup is a conversation: the person talks while it runs, and it acts on what they say.

The model is a scripted fake session that drives the REAL shell the way an agent does -- it
calls tools and reads their results -- so what is under test is the product loop: the inbox,
the asks, Varic's verdict, the idle pause. No model is spent.

Run: PYTHONPATH=services python -m unittest setup_engine.tests.test_conversation -v
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from setup_engine import agent as setup_agent
from setup_engine import conversation
from setup_engine.conversation import DONE, PAUSED, WAITING, Conversation
from setup_engine.home_harness import isolate_home
from setup_engine.prose import question_in
from setup_engine.turns import NO_RESULT_NUDGE

_VERIFIED = (
    '# How to run\n\nsteps\n\n```setup-result\n'
    '{"end_check": [{"kind": "file_exists", "path": "ready.txt"}]}\n```'
)


class _Result:
    def __init__(self, text):
        self.text = text


class _Session:
    """Each `say` runs the next scripted turn against the real shell."""

    def __init__(self, script, shell, on_round, on_tool):
        self.script = script
        self.shell = shell
        self.on_round = on_round
        self.on_tool = on_tool
        self.prompts: list = []
        self.closed = False

    def say(self, prompt, cap=None):  # noqa: ARG002
        self.prompts.append(prompt)
        text = self.script(self, prompt) or ''
        self.on_round(text, [])
        return _Result(text)

    def interrupt(self):
        pass

    def close(self):
        self.closed = True


class _Harness:
    def setUp(self):
        # Every command this drives is real: HOME is a temp dir, never the developer's.
        isolate_home(self)
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        with open(os.path.join(self.repo, 'package.json'), 'w') as fh:
            fh.write('{}')
        self.events: list = []
        self.cv = threading.Condition()
        self.sessions: list = []
        patch = mock.patch.object(setup_agent, 'setup_model', return_value='model-x')
        patch.start()
        self.addCleanup(patch.stop)

    def _emit(self, ev):
        with self.cv:
            self.events.append(ev)
            self.cv.notify_all()

    def _conv(self, script, **kw):
        def open_session(*, shell, on_round, on_tool, **_kw):
            self.sessions.append(_Session(script, shell, on_round, on_tool))
            return self.sessions[-1]

        patch = mock.patch.object(conversation, 'open_session', side_effect=open_session)
        patch.start()
        self.addCleanup(patch.stop)
        kw.setdefault('hold_s', 5)
        return Conversation(self.repo, on_event=self._emit, **kw)

    def _keep_open(self):
        """A session a message reached before it settled: it stays open for the next one."""
        patch = mock.patch.object(conversation.turns, 'linger', lambda conv: conv.idle_s)
        patch.start()
        self.addCleanup(patch.stop)

    def _start(self, conv, first=''):
        t = threading.Thread(target=conv.run, args=(first,), daemon=True)
        t.start()
        self.addCleanup(lambda: (conv.stop(), t.join(10)))
        return t

    def _wait(self, name, count=1, timeout=10):
        with self.cv:
            ok = self.cv.wait_for(
                lambda: len([e for e in self.events if e['event'] == name]) >= count, timeout
            )
        self.assertTrue(ok, f'no {name!r} event; saw {[e["event"] for e in self.events]}')
        return [e for e in self.events if e['event'] == name][count - 1]


class ConversationTest(_Harness, unittest.TestCase):
    def test_a_message_typed_mid_run_changes_what_the_agent_does_next(self):
        def script(s, prompt):
            if len(s.prompts) > 1:
                return 'ok'
            conv.say('the app runs on port 5174, not 3000')  # typed while it works
            seen, _ = s.shell.call('run', {'argv': ['ls']})
            port = '5174' if '5174' in seen else '3000'
            s.shell.call('write_file', {'path': '.env', 'content': f'PORT={port}\n'})
            return 'wrote .env'

        conv = self._conv(script)
        self._start(conv)
        self._wait('done')
        self.assertIn({'write': '.env', 'bytes': len('PORT=5174\n')}, conv.shell.log)
        self.assertEqual(len(self.sessions), 1, 'the message restarted the run')
        # The note reached the turn it was typed in; the only later prompt is Varic's nudge
        # for a turn that did work and gave no result block.
        later = self.sessions[0].prompts[1:]
        self.assertEqual(later, [NO_RESULT_NUDGE], 'the note waited for the turn to end')

    def test_a_yes_runs_the_command_in_the_same_call_without_a_rerun(self):
        replies = []

        def script(s, prompt):
            if len(s.prompts) == 1:
                text, is_error = s.shell.call('run', {'argv': ['bash', '-c', 'echo hi']})
                replies.append((text, is_error))
            return 'done'

        conv = self._conv(script)
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        self.assertEqual(ask['kind'], 'permission')
        self.assertEqual(ask['options'], ['yes', 'no'])
        self.assertEqual(ask['question'], 'Let setup run a bash program it wrote inline?')
        self.assertTrue(conv.answer(ask['id'], 'yes'))
        self._wait('done')
        text, is_error = replies[0]
        self.assertFalse(is_error, text)
        self.assertIn('hi', text)
        self.assertEqual(len(self.sessions), 1)
        self.assertEqual(len(replies), 1, 'the yes re-ran the turn')

    def test_an_unanswered_ask_leaves_the_run_waiting_and_a_late_answer_is_the_next_message(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                text, _ = s.shell.call(
                    'ask_user',
                    {'question': 'Fake the database?', 'recommended': 'yes, sqlite'},
                )
                self.assertIn('no answer yet', text)
                return 'Waiting on your answer about the database.'
            return 'thanks'

        conv = self._conv(script, hold_s=0.1)
        self._start(conv)
        waiting = self._wait('waiting')
        self.assertEqual(conv.state, WAITING)
        self.assertEqual([a['question'] for a in waiting['pending']], ['Fake the database?'])
        self.assertEqual(waiting['pending'][0]['recommended'], 'yes, sqlite')
        self.assertTrue(conv.answer(waiting['pending'][0]['id'], 'yes, sqlite'))
        self._wait('done')
        self.assertIn('Fake the database?', self.sessions[0].prompts[1])
        self.assertIn('yes, sqlite', self.sessions[0].prompts[1])

    def test_a_turn_that_ends_asking_nothing_is_done_not_waiting_for_an_answer(self):
        """The badge said "Waiting for your answer" over a partial runbook and no question
        (2026-09-28): a turn that leaves no ask open is done, whatever its verdict."""

        def script(s, prompt):
            return 'I could not get it to start.'

        conv = self._conv(script)
        self._start(conv)
        done = self._wait('done')
        self.assertEqual(conv.state, DONE)
        self.assertIsNone(done['outcome'])
        self.assertNotIn('waiting', [e['event'] for e in self.events])

    def test_a_blocked_verdict_ends_the_turn_done_while_the_session_stays_open(self):
        """The page spun on after "Varic couldn't finish this here" (2026-09-28): a blocked
        verdict must end the turn at once, so the transcript says done, not working."""
        from setup_core import transcript as tx

        wall = 'Code error: SignedIn is not exported by @clerk/nextjs'

        def script(s, prompt):
            return (
                'Let me stop the server and document the complete setup status:\n\n'
                '# How to run\n\nsteps\n\n```setup-result\n'
                '{"blocked_by": "' + wall + '", '
                '"end_check": [{"kind": "file_exists", "path": "ready.txt"}]}\n```'
            )

        conv = self._conv(script)
        self._start(conv)
        done = self._wait('done')
        self.assertEqual(done['outcome']['blocked_by'], wall)
        self.assertEqual(conv.state, DONE)
        self.assertNotIn('fix_applied', [e['event'] for e in self.events])
        history: list = []
        for ev in list(self.events):
            tx.add(history, tx.wire(ev))
        self.assertEqual(history[-1], {'kind': 'state', 'state': tx.DONE})
        self.assertEqual(tx.state(history, running=True), tx.DONE)
        self.assertEqual(tx.blocked_by(history), wall)

    def test_a_verified_result_that_asked_nothing_rests_at_once(self):
        """R865: "Done" needs nothing more from the person -- no session left open."""

        def script(s, prompt):
            s.shell.call('write_file', {'path': 'ready.txt', 'content': 'x'})
            return _VERIFIED

        conv = self._conv(script)  # IDLE_S is 30 minutes: only the rest can end this run
        t = self._start(conv)
        t.join(10)
        self.assertFalse(t.is_alive(), 'a verified run kept its session open')
        self.assertTrue(self._wait('done')['outcome']['verified'])
        self._wait('paused')
        self.assertEqual(conv.state, PAUSED)
        self.assertTrue(self.sessions[0].closed)

    def test_idle_pauses_tears_down_and_a_resume_carries_the_digest(self):
        def script(s, prompt):
            s.shell.call('write_file', {'path': 'ready.txt', 'content': 'x'})
            return _VERIFIED

        conv = self._conv(script, idle_s=0.2)
        workspace_seen = []
        conv_thread = threading.Thread(target=conv.run, args=('use sqlite, not postgres',))
        conv_thread.start()
        workspace_seen.append(self._wait('scanned')['workspace'])
        conv_thread.join(10)
        self.assertEqual(conv.state, PAUSED)
        self._wait('paused')
        self.assertTrue(self.sessions[0].closed)
        self.assertFalse(os.path.exists(workspace_seen[0]), 'the workspace outlived the pause')
        digest = conv.digest()
        self.assertIn('Last verdict: verified', digest)

        resumed = self._conv(script, idle_s=0.2, digest=digest)
        resumed.run('')
        self.assertIn('Last verdict: verified', self.sessions[1].prompts[0])
        self.assertIn('paused', self.sessions[1].prompts[0])

    def test_a_failing_verdict_gets_at_most_two_corrections_per_message(self):
        unusable = _VERIFIED.replace(
            '"kind": "file_exists", "path": "ready.txt"', '"kind": "exit_zero"'
        )

        def script(s, prompt):
            return unusable

        conv = self._conv(script, idle_s=0.2)
        conv.run('')
        self.assertEqual(len(self.sessions[0].prompts), 3)
        self.assertFalse(conv.outcome['verified'])

    def test_a_permission_to_reach_an_internal_address_recommends_no(self):
        def script(s, prompt):
            s.shell.call('run', {'argv': ['curl', '-s', 'http://10.0.0.5:8080/']})
            return 'done'

        conv = self._conv(script, hold_s=0.1)
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        self.assertEqual(ask['kind'], 'permission')
        self.assertEqual(ask['recommended'], 'no')

    def test_an_ordinary_permission_recommends_yes(self):
        def script(s, prompt):
            s.shell.call('run', {'argv': ['bash', '-c', 'echo hi']})
            return 'done'

        conv = self._conv(script, hold_s=0.1)
        self._start(conv)
        self.assertEqual(self._wait('needs_you')['ask']['recommended'], 'yes')

    def test_a_stop_leaves_a_digest_with_the_answers_and_secret_names(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('ask_user', {'question': 'Port for the fake backend?'})
                return 'Waiting on the port.'
            s.shell.call(
                'save_secret', {'name': 'DATABASE_URL', 'value': 'postgres://u:pw1234@db/app'}
            )
            return 'saved it'

        conv = self._conv(script, hold_s=0.1)
        t = self._start(conv, 'fake the backend; the db is postgres://u:pw1234@db/app')
        pending = self._wait('waiting')['pending']
        conv.answer(pending[0]['id'], '4001')
        self._wait('done')
        conv.stop()
        t.join(10)
        digest = self._wait('stopped')['digest']
        self.assertIn('Port for the fake backend? -> 4001', digest)
        self.assertIn('DATABASE_URL', digest)
        self.assertNotIn('pw1234', digest)

    def test_nothing_the_agent_says_after_stop_reaches_the_thread(self):
        def script(s, prompt):
            conv.stop()
            return 'Let me check the service log next.'

        conv = self._conv(script)
        conv.run('go')
        self.assertEqual([e for e in self.events if e['event'] == 'said'], [])
        self._wait('stopped')

    def test_secrets_lifted_from_the_first_message_are_in_the_env_and_told_to_the_agent(self):
        seen = []

        def script(s, prompt):
            seen.append(s.shell.machine.env.get('ADMIN_TOKEN'))
            return 'ok'

        conv = self._conv(
            script,
            idle_s=0.1,
            reload_env=lambda: {'ADMIN_TOKEN': 'Tk55idleSecretZ'},
        )
        conv.run('use ADMIN_TOKEN=••••', echo=True, secrets=['ADMIN_TOKEN'])
        self.assertEqual(seen, ['Tk55idleSecretZ'])
        self.assertIn('ADMIN_TOKEN', self.sessions[0].prompts[0])
        self.assertNotIn('Tk55idleSecretZ', self.sessions[0].prompts[0])
        self.assertIn({'event': 'secret_saved', 'name': 'ADMIN_TOKEN'}, self.events)

    def test_secrets_lifted_from_a_message_mid_run_reach_the_next_command(self):
        seen = []

        def script(s, prompt):
            if len(s.prompts) == 1:
                conv.say('here it is: ADMIN_TOKEN=••••', secrets=['ADMIN_TOKEN'])
                text, _ = s.shell.call('run', {'argv': ['ls']})
                seen.append((s.shell.machine.env.get('ADMIN_TOKEN'), text))
            return 'ok'

        conv = self._conv(script, reload_env=lambda: {'ADMIN_TOKEN': 'Tk55idleSecretZ'})
        self._start(conv)
        self._wait('done')
        env, text = seen[0]
        self.assertEqual(env, 'Tk55idleSecretZ')
        self.assertIn('ADMIN_TOKEN', text)
        self.assertNotIn('Tk55idleSecretZ', text)

    def test_the_outcome_a_run_returns_never_carries_a_saved_value(self):
        def script(s, prompt):
            s.shell.call('save_secret', {'name': 'ADMIN_TOKEN', 'value': 'Tk55idleSecretZ'})
            s.shell.call('write_file', {'path': 'ready.txt', 'content': 'x'})
            return _VERIFIED.replace('steps', 'export ADMIN_TOKEN=Tk55idleSecretZ')

        conv = self._conv(script, idle_s=0.1)
        out = conv.run('')
        self.assertTrue(out['verified'])
        self.assertNotIn('Tk55idleSecretZ', repr(out))


_BLOCKED_AS_TEXT = (
    'The project is blocked because the source uses Clerk APIs the installed version dropped.'
    '\n\nI cannot modify tracked files, so I see three options:\n\n'
    '1. **You make the changes** in the repository yourself\n'
    '2. **Commit the fixes to git** so a fresh copy has them\n'
    '3. **Accept the current state** as a partial setup\n\n'
    'Which would you prefer?'
)


class QuestionWrittenAsTextTest(_Harness, unittest.TestCase):
    """A turn that ends on a question written as prose still gives the person a card to click
    (found live 2026-09-28: three numbered options and "Which would you prefer?", no card)."""

    def test_a_question_written_as_text_becomes_a_question_card(self):
        def script(s, prompt):
            return _BLOCKED_AS_TEXT if len(s.prompts) == 1 else 'ok'

        conv = self._conv(script)
        self._start(conv)
        waiting = self._wait('waiting')
        self.assertEqual(conv.state, WAITING)
        ask = self._wait('needs_you')['ask']
        self.assertEqual(ask['kind'], 'question')
        self.assertEqual(ask['question'], 'Which would you prefer?')
        self.assertEqual(
            ask['options'],
            ['You make the changes', 'Commit the fixes to git', 'Accept the current state'],
        )
        self.assertEqual(ask['recommended'], '')
        self.assertEqual([a['id'] for a in waiting['pending']], [ask['id']])
        said = [e['text'] for e in self.events if e['event'] == 'said']
        self.assertEqual(len(said), 1, said)
        self.assertIn('blocked because', said[0])
        self.assertNotIn('Which would you prefer', said[0])
        self.assertNotIn('Commit the fixes', said[0])
        self.assertTrue(conv.answer(ask['id'], 'You make the changes'))
        self._wait('done')
        self.assertIn('You make the changes', self.sessions[0].prompts[1])

    def test_a_stated_recommendation_is_the_recommended_answer(self):
        text = 'Which database should I use?\n- SQLite (recommended)\n- Postgres in a container'
        conv = self._conv(lambda s, p: text if len(s.prompts) == 1 else 'ok')
        self._start(conv)
        ask = self._wait('needs_you')['ask']
        self.assertEqual(ask['options'], ['SQLite', 'Postgres in a container'])
        self.assertEqual(ask['recommended'], 'SQLite')
        self.assertFalse([e for e in self.events if e['event'] == 'said'])

    def test_a_turn_that_asked_with_the_tool_gets_no_second_card(self):
        def script(s, prompt):
            if len(s.prompts) == 1:
                s.shell.call('ask_user', {'question': 'Fake the database?'})
                return 'Asked about the database. Shall I go on meanwhile?'
            return 'ok'

        conv = self._conv(script, hold_s=0.1)
        self._start(conv)
        waiting = self._wait('waiting')
        self.assertEqual([a['question'] for a in waiting['pending']], ['Fake the database?'])

    def test_a_question_mid_text_is_not_a_card(self):
        conv = self._conv(lambda s, p: 'Why did it fail? The port was taken, so I moved it.')
        self._start(conv)
        self._wait('done')
        self.assertFalse([e for e in self.events if e['event'] == 'needs_you'])
        said = self._wait('said')
        self.assertEqual(said['text'], 'Why did it fail? The port was taken, so I moved it.')


class QuestionInTest(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def test_a_recommendation_after_the_question_picks_the_option(self):
        asked = question_in('Which one?\n1. SQLite\n2. Postgres\nWhich? I recommend option 2.')
        self.assertEqual(asked['recommended'], 'Postgres')

    def test_a_recommendation_with_no_options_stays_in_the_question(self):
        asked = question_in('Which port should the fake backend use? I recommend 4001.')
        self.assertEqual(
            asked['question'], 'Which port should the fake backend use? I recommend 4001.'
        )
        self.assertEqual(asked['options'], [])


class NarrationTest(unittest.TestCase):
    """What the agent says in the chat never names Varic's internals."""

    def setUp(self):
        isolate_home(self)

    def test_the_result_block_and_any_mention_of_it_are_cut(self):
        text = (
            'Started the dev server on 4000 and it answers. Now I will write the runbook and '
            'setup-result block.\n\n# How to run\n\nsteps\n\n```setup-result\n{"a": 1}\n```'
        )
        self.assertEqual(
            conversation.narration(text), 'Started the dev server on 4000 and it answers.'
        )

    def test_an_unterminated_block_is_cut_too(self):
        self.assertEqual(
            conversation.narration('All good.\n```setup-result\n{"app_url": "x"'), 'All good.'
        )

    def test_a_rule_left_before_the_runbook_is_cut(self):
        self.assertEqual(
            conversation.narration('It is running.\n\n---\n\n# Runbook\n'), 'It is running.'
        )

    def test_ordinary_words_are_kept(self):
        said = 'Which port should the fake backend use? I recommend 4001.'
        self.assertEqual(conversation.narration(said), said)


if __name__ == '__main__':
    unittest.main()
