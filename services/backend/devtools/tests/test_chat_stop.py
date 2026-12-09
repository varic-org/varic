"""Stop means the AI stops, on this computer too.

Pressing Stop on a reply ends the turn: the model is asked nothing more, the Claude CLI of
a subscription turn is ended and its place given back, and no reply is saved. Leaving
without pressing it -- a closed window, a dropped connection -- still finishes and saves
the reply (`test_chat_turn_outlives`). And a conversation takes one turn at a time: a
second send while the first is still running is refused before anything is written.

Everything is real but the model, as in `test_chat_turn_outlives`.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_stop
    infra/scripts/backend_tests.sh devtools.tests.test_chat_stop
"""

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connections
from django.test import Client, TransactionTestCase, tag

from .. import api, chat_detach, subscription_llm
from ..factories import give_anthropic, mkproject
from ..models import DevToolsConversation, DevToolsMessage, Project
from ..subscription_harness import KEY, MODEL, FakeSession, frames
from .test_chat_turn_outlives import (
    FIRST,
    _Model,
    _Paused,
    _Watched,
    roles,
    stopped,
    watch_until,
)
from .test_local_box import _Create

SESSION = 'llm_core.harnesses.claude.session.ClaudeSession'
#: What the app mints for a send, so it can stop the turn before it knows the conversation.
TURN = '0b8f1c1e-5a0c-4a53-9a39-2f6f3a1d7e10'
BUSY = 'The previous reply in this chat is still finishing. Try again in a moment.'


class _Killable(_Paused):
    """The CLI caught mid-turn, which says nothing more until it is ended, and then dies."""

    def say(self, prompt):
        self.kwargs['on_delta'](FIRST)
        self.release.wait(10)
        raise RuntimeError('pipe closed')


def said(response) -> list:
    """What is left of the stream, to its end, without the keepalives and the frame that
    names the turn's conversation (`AWorkspaceChatStopsToo` reads that one)."""
    return [
        f for f in frames(response) if f != {'keepalive': True} and set(f) != {'conversation_id'}
    ]


class _Stops(_Watched):
    def stop(self, project=None, **named):
        return self.client.post(
            f'/api/devtools/chat/stop/?project_id={(project or self.project).id}',
            named,
            content_type='application/json',
        )

    def started(self, **send):
        res = self.send(**send)
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
        return res

    def held_before_the_stream(self, **send):
        """A send caught after the route's checks and before its stream opens, on a thread
        of its own. `(resume, result)`: set the one, and `result()` is its frames."""
        entered, resume, real = threading.Event(), threading.Event(), api._prepare_attachments
        got = {}

        def slow(*args, **kwargs):
            entered.set()
            resume.wait(10)
            return real(*args, **kwargs)

        def post():
            client = Client()
            client.force_login(User.objects.get(username='me'))
            try:
                res = client.post(
                    f'/api/devtools/chat/stream/?project_id={self.project.id}',
                    {'message': 'And then?', 'model': MODEL, **send},
                    content_type='application/json',
                )
                got['status'], got['frames'] = res.status_code, said(res)
            finally:
                connections.close_all()

        self.patched('devtools.api._prepare_attachments', slow)
        sender = threading.Thread(target=post)
        sender.start()
        self.addCleanup(sender.join, 10)
        self.addCleanup(resume.set)
        self.assertTrue(entered.wait(5))

        def result():
            resume.set()
            sender.join(10)
            return got.get('status'), got.get('frames')

        return result


class StopMeansTheAiStops(_Stops):
    def test_stop_ends_a_reply_on_the_subscription(self):
        self.patched(SESSION, _Killable)
        res = self.started(turn_key=TURN)  # a new conversation: the key is all the app has
        watch_until(res, 'delta')
        stop = self.stop(turn_key=TURN)
        self.assertEqual((stop.status_code, stop.json()), (200, {'stopped': True}))
        # The stream the person was reading ends, with no reply and no failure in it --
        # now, not when the CLI next has something to say.
        pressed = time.monotonic()
        self.assertEqual(said(res), [])
        self.assertLess(time.monotonic() - pressed, 5, 'Stop waited for the CLI to speak')
        (session,) = FakeSession.made
        self.assertTrue(session.ended, 'Stop left the Claude CLI running')
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)
        self.settle()
        self.assertEqual(roles(), ['user'], 'a stopped reply was saved')
        self.assertEqual(stopped(), [True], 'reopened, the chat would not read Stopped')

    def test_stop_between_rounds_asks_the_model_nothing_more(self):
        model = _Model(self.go)
        project = self.keyed(model)
        reading, resume, read = threading.Event(), threading.Event(), api._execute_tool

        def slow(*args, **kwargs):
            reading.set()
            resume.wait(10)
            return read(*args, **kwargs)

        self.patched('devtools.api._execute_tool', slow)
        res = self.started(project=project)
        self.assertTrue(reading.wait(5))
        conversation = str(DevToolsConversation.objects.get(project=project).id)
        stop = self.stop(project, conversation_id=conversation)
        self.assertEqual(stop.json(), {'stopped': True})
        resume.set()
        self.assertEqual(said(res), [{'status': 'Reading notes.txt...'}])
        self.assertEqual(model.threads, ['varic-chat-turn'], 'the model was asked again')
        self.assertEqual(roles(), ['user'], 'a stopped reply was saved')

    def test_stop_while_the_model_is_answering_saves_nothing(self):
        # A round already at the vendor is not cut short; the turn ends when it does.
        model = _Model(self.go)
        project = self.keyed(model)
        res = self.started(project=project, turn_key=TURN)
        deadline = time.monotonic() + 5
        while len(model.threads) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(model.threads), 2, 'the model was never asked for its answer')
        self.assertEqual(self.stop(project, turn_key=TURN).json(), {'stopped': True})
        self.go.set()
        self.assertEqual(said(res), [{'status': 'Reading notes.txt...'}])
        self.assertEqual(roles(), ['user'], 'a stopped reply was saved')

    def test_stop_before_the_stream_opens_stops_the_turn(self):
        conversation = said(self.send())[-1]['conversation_id']
        result = self.held_before_the_stream(conversation_id=conversation)
        # Arriving is running: the conversation takes no other send, and Stop can name it.
        second = self.send(message='Too soon', conversation_id=conversation)
        self.assertEqual(second.status_code, 409, 'a second reply started beside one arriving')
        self.assertEqual(second.json()['detail'], BUSY)
        stop = self.stop(conversation_id=conversation)
        self.assertEqual((stop.status_code, stop.json()), (200, {'stopped': True}))
        self.assertEqual(result(), (200, []))
        self.settle()
        self.assertEqual(len(FakeSession.made), 1, 'a stopped turn reached the model')
        self.assertEqual(roles(), ['user', 'assistant', 'user'], 'a stopped reply was saved')
        self.assertEqual(stopped(), [False, True])
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)
        self.assertEqual((chat_detach._turns, chat_detach._keys), ({}, {}))

    def test_stop_before_a_new_conversation_has_said_anything(self):
        result = self.held_before_the_stream(turn_key=TURN)
        stop = self.stop(turn_key=TURN)
        self.assertEqual((stop.status_code, stop.json()), (200, {'stopped': True}))
        self.assertEqual(result(), (200, []))
        self.settle()
        self.assertEqual(FakeSession.made, [], 'a stopped turn reached the model')
        self.assertEqual(roles(), ['user'], 'a stopped reply was saved')
        self.assertEqual(stopped(), [True], 'a turn stopped before it ran was not kept')
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)

    def test_stop_as_the_cli_is_about_to_start_sends_it_nothing(self):
        # The last moment before the prompt goes to the CLI: its tools are being mounted.
        mount = subscription_llm.ReaderTools

        def stopped_here(*args, **kwargs):
            client = Client()
            client.force_login(User.objects.get(username='me'))
            client.post(
                f'/api/devtools/chat/stop/?project_id={self.project.id}',
                {'turn_key': TURN},
                content_type='application/json',
            )
            return mount(*args, **kwargs)

        self.patched('devtools.subscription_llm.ReaderTools', stopped_here)
        self.assertEqual(said(self.started(turn_key=TURN)), [])
        self.settle()
        self.assertEqual(FakeSession.made, [], 'a stopped turn reached the CLI')
        self.assertEqual(roles(), ['user'])
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)

    def test_a_stop_that_overtakes_its_send_still_stops_it(self):
        early = self.stop(turn_key=TURN)
        self.assertEqual((early.status_code, early.json()), (200, {'stopped': False}))
        self.assertEqual(said(self.started(turn_key=TURN)), [])
        self.settle()
        self.assertEqual(FakeSession.made, [], 'a stopped turn reached the model')
        self.assertEqual(roles(), ['user'])
        # It was for that one send. The next has a key of its own, and runs.
        self.assertIn('done', said(self.started(turn_key='another-send'))[-1])
        self.assertEqual(stopped(), [True, False])

    def test_a_stop_nobody_came_for_is_forgotten(self):
        with patch.object(chat_detach, 'MARK_S', -1):
            self.stop(turn_key=TURN)
        self.assertIn('done', said(self.started(turn_key=TURN))[-1])

    def test_a_late_stop_does_not_stop_the_next_send(self):
        done = said(self.started(turn_key=TURN))[-1]
        conversation = done['conversation_id']
        for named in ({'conversation_id': conversation}, {'turn_key': TURN}):
            late = self.stop(**named)
            self.assertEqual((late.status_code, late.json()), (200, {'stopped': False}))
        again = self.started(conversation_id=conversation, turn_key='the-next-send')
        kinds = [next(iter(f)) for f in said(again)]
        self.assertEqual(kinds, ['delta', 'done'], 'a stop for the last reply stopped this one')
        self.assertEqual(roles().count('assistant'), 2)

    def test_a_second_send_waits_for_the_first_reply_to_end(self):
        self.patched(SESSION, _Paused)
        res = self.started()
        watch_until(res, 'delta')
        conversation = str(DevToolsConversation.objects.get().id)
        for route in ('chat/stream',):
            second = self.send(message='And then?', route=route, conversation_id=conversation)
            self.assertEqual(second.status_code, 409, f'two replies ran in one chat ({route})')
            self.assertEqual(second.json()['detail'], BUSY)
        self.assertEqual(roles(), ['user'])  # nothing of the refused sends was stored
        elsewhere = self.send(message='A different chat')
        self.assertEqual(elsewhere.status_code, 200, getattr(elsewhere, 'content', b''))
        self.go.set()
        self.assertIn('done', said(res)[-1])  # the first reply: unharmed, and saved
        self.assertIn('done', said(elsewhere)[-1])
        mine = DevToolsMessage.objects.filter(conversation_id=conversation)
        self.assertEqual(sorted(mine.values_list('role', flat=True)), ['assistant', 'user'])
        third = self.send(message='And then?', conversation_id=conversation)
        self.assertEqual(third.status_code, 200, getattr(third, 'content', b''))
        self.assertIn('done', said(third)[-1])
        self.assertEqual(mine.filter(role='assistant').count(), 2)

    def test_stop_cannot_name_a_turn_that_is_not_yours(self):
        self.patched(SESSION, _Paused)
        res = self.started(turn_key=TURN)
        watch_until(res, 'delta')
        conversation = str(DevToolsConversation.objects.get().id)
        other = Project.objects.get(
            pk=self.create(name='Other', repo_path=str(self.repo)).json()['id']
        )
        self.assertEqual(self.stop(other, conversation_id=conversation).status_code, 404)
        self.assertEqual(self.stop(conversation_id='not-a-conversation').status_code, 404)
        # A key is looked up among the asker's own turns on that project: no 404 to read.
        mine = self.stop(other, turn_key=TURN)
        self.assertEqual((mine.status_code, mine.json()), (200, {'stopped': False}))
        stranger = User.objects.create_user('stranger', password='pw')
        theirs = mkproject(owner=stranger, name='Theirs')
        self.client.force_login(stranger)
        self.assertEqual(self.stop(conversation_id=conversation).status_code, 404)
        self.assertEqual(self.stop(turn_key=TURN).status_code, 404)  # not their project
        self.assertEqual(self.stop(theirs, conversation_id=conversation).status_code, 404)
        guess = self.stop(theirs, turn_key=TURN)
        self.assertEqual((guess.status_code, guess.json()), (200, {'stopped': False}))
        # And none of them stopped it.
        self.go.set()
        self.assertIn('done', said(res)[-1])


class AWorkspaceChatStopsToo(_Stops):
    """The workspace AI Chat has no project, and on this computer its turn outlives its
    stream all the same: pressing Stop is what ends it, and the chat it was in is named
    before anything else, so the app can keep it."""

    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace
        self.model = _Model(self.go)
        client = SimpleNamespace(messages=self.model)
        self.patched('llm_core.vendor_http.anthropic_client', lambda _key: client)
        self.patched('devtools.chat_workspace.subscription', lambda *_args: None)
        self.patched('devtools.chat_workspace.claude_key', lambda _ws: KEY)

    def post(self, route, body):
        return self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/{route}/', body, content_type='application/json'
        )

    def test_stop_ends_a_workspace_reply_and_saves_none(self):
        res = self.post('chat/stream', {'message': 'Hi?', 'model': MODEL, 'turn_key': TURN})
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
        named = watch_until(res, 'conversation_id')
        conversation = DevToolsConversation.objects.get()
        self.assertIsNone(conversation.project)
        self.assertEqual(named, {'conversation_id': str(conversation.id)})
        deadline = time.monotonic() + 5
        while len(self.model.threads) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.model.threads, ['varic-chat-turn'] * 2, 'it ran with its request')
        stop = self.post('chat/stop', {'turn_key': TURN})
        self.assertEqual((stop.status_code, stop.json()), (200, {'stopped': True}))
        self.go.set()
        self.assertEqual(said(res), [{'status': 'Reading notes.txt...'}])
        self.assertEqual(roles(), ['user'], 'a stopped reply was saved')
        self.assertEqual(stopped(), [True], 'reopened, the chat would not read Stopped')

    def test_hosted_a_workspace_chat_ends_with_its_request(self):
        # Hosted is never `inproc`: the turn runs with its request, so there is nothing to
        # stop by name; aborting the request is its Stop. It still names its conversation.
        with self.settings(BOX_RPC_TRANSPORT='redis'):
            res = self.post('chat/stream', {'message': 'Hi?', 'model': MODEL, 'turn_key': TURN})
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
            body = iter(res.streaming_content)
            named = json.loads(next(body).decode()[6:])
            self.assertEqual(named, {'conversation_id': str(DevToolsConversation.objects.get().id)})
            self.assertEqual(next(body).decode(), 'data: {"status": "Reading notes.txt..."}\n\n')
            stop = self.post('chat/stop', {'turn_key': TURN})
            self.assertEqual((stop.status_code, stop.json()), (200, {'stopped': False}))
            self.assertEqual(chat_detach._turns, {})
            res.close()
        self.assertEqual(self.model.threads, ['MainThread'], 'it ran off its request')
        self.assertEqual(roles(), ['user'])


@tag('desktop')
class HostedStopsWithItsRequest(TransactionTestCase):
    """A project that does not run on this computer: aborting the request is its Stop."""

    def setUp(self):
        _Create.setUp(self)
        self.project = mkproject(owner=User.objects.get(username='me'), name='Cloud')
        give_anthropic(self.project, KEY, validated=True)

    def test_there_is_nothing_to_stop_by_name(self):
        model = _Model(threading.Event(), wait_s=0)
        client = SimpleNamespace(messages=model)
        with patch('llm_core.vendor_http.anthropic_client', lambda _key: client):
            res = self.client.post(
                f'/api/devtools/chat/stream/?project_id={self.project.id}',
                {'message': 'What is in notes.txt?', 'model': MODEL},
                content_type='application/json',
            )
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
            # Its first frame names its conversation, as on this computer; then the turn's own.
            body = iter(res.streaming_content)
            named = json.loads(next(body).decode()[6:])
            self.assertEqual(named, {'conversation_id': str(DevToolsConversation.objects.get().id)})
            self.assertEqual(next(body).decode(), 'data: {"status": "Reading notes.txt..."}\n\n')
            stop = self.client.post(
                f'/api/devtools/chat/stop/?project_id={self.project.id}',
                {'conversation_id': str(DevToolsConversation.objects.get().id)},
                content_type='application/json',
            )
            self.assertEqual((stop.status_code, stop.json()), (200, {'stopped': False}))
            self.assertEqual(chat_detach._turns, {})
            res.close()
        self.assertEqual(roles(), ['user'])
