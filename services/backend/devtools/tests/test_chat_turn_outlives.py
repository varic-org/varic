"""A reply the person stopped watching is still finished and saved, on this computer.

The turn of a project on this computer does not belong to the response that shows it: the
app's stream ends part-way (a closed window, a dropped pipe) and the answer, its tokens and
its cost are in the conversation all the same -- on the Claude subscription and on an API
key. Only pressing Stop ends it (`test_chat_stop`). A hosted turn still ends with its
request.

Everything is real but the model: the route, the frames, the rows, the slots. The model is
the scripted CLI of `subscription_harness`, or an Anthropic client that waits to be told.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_turn_outlives
    infra/scripts/backend_tests.sh devtools.tests.test_chat_turn_outlives
"""

import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TransactionTestCase, tag

from .. import chat_detach, subscription_llm
from ..factories import give_anthropic, mkproject
from ..models import DevToolsMessage, Project
from ..subscription_harness import KEY, MODEL, FakeSession, _OnTheSubscription, _Result, frames
from .test_chat_usage_rounds import _Round, _usage
from .test_local_box import _Create

FIRST, SECOND = 'I will read it.', 'It says hello, and nobody was watching.'
ANSWER = 'notes.txt holds your edit.'
#: The threads a turn runs on. One left alive holds a database connection past its test.
TURN_THREADS = ('varic-chat-turn', 'varic-subscription-turn')


class _Paused(FakeSession):
    """The CLI caught mid-turn: it says its first round, waits for `go`, then answers --
    or, with `fails`, its process dies instead."""

    go = threading.Event()
    fails = False

    def say(self, prompt):
        say = self.kwargs['on_delta']
        say(FIRST)
        type(self).go.wait(10)
        if type(self).fails:
            raise RuntimeError('pipe closed')
        say(SECOND)
        return _Result(f'{FIRST}\n\n{SECOND}')


class _Model:
    """Anthropic's client, scripted: round 1 asks for a file, round 2 waits for `go` (or
    `wait_s`, whichever is first) and answers. `threads` is where each round was asked."""

    def __init__(self, go, wait_s=10):
        self.go, self.wait_s, self.threads = go, wait_s, []

    def stream(self, **_kw):
        self.threads.append(threading.current_thread().name)
        if len(self.threads) == 1:
            read = SimpleNamespace(
                type='tool_use', id='t1', name='read_file', input={'path': 'notes.txt'}
            )
            return _Round([read], 'let me look', 'tool_use', _usage(400, 30, 0, 0))
        self.go.wait(self.wait_s)
        text = SimpleNamespace(type='text', text=ANSWER)
        return _Round([text], ANSWER, 'end_turn', _usage(430, 28, 0, 0))


def watch_until(response, kind) -> dict:
    """Read the stream as the app does, up to the first `kind` frame, and no further."""
    for chunk in response.streaming_content:
        frame = json.loads(chunk.decode()[6:])
        if kind in frame:
            return frame
    raise AssertionError(f'the stream ended with no {kind} frame')


def roles() -> list:
    return list(DevToolsMessage.objects.values_list('role', flat=True))


def stopped() -> list:
    """Each question's `stopped`: what a reopened chat reads "Stopped" under."""
    return list(DevToolsMessage.objects.filter(role='user').values_list('stopped', flat=True))


class _Watched(_OnTheSubscription):
    """A turn caught part-way, and every thread it ran on finished before the test is.
    No test of its own: `test_chat_stop` builds on it too."""

    def setUp(self):
        super().setUp()
        self.go = _Paused.go = threading.Event()
        _Paused.fails = False
        self.addCleanup(self.settle)

    def settle(self):
        """Let every turn still running finish, and wait until it has."""
        self.go.set()
        for thread in threading.enumerate():
            if thread.name in TURN_THREADS:
                thread.join(10)

    def patched(self, target, value):
        patcher = patch(target, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def keyed(self, model: _Model):
        """A second project on this computer, on its own Anthropic API key, with `model`
        as the vendor."""
        res = self.create(name='Keyed', repo_path=str(self.repo), model_access='api_key')
        project = Project.objects.get(pk=res.json()['id'])
        give_anthropic(project, KEY, validated=True)
        client = SimpleNamespace(messages=model)
        self.patched('llm_core.vendor_http.anthropic_client', lambda _key: client)
        return project

    def reply(self, wait_s=5):
        """The assistant's row once the turn has written it; None if it never does."""
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            row = DevToolsMessage.objects.filter(role='assistant').first()
            if row is not None:
                return row
            time.sleep(0.02)
        return None


class TheTurnOutlivesItsWatcher(_Watched):
    def test_a_reply_the_person_stopped_watching_is_still_saved(self):
        self.patched('llm_core.harnesses.claude.session.ClaudeSession', _Paused)
        res = self.send()
        self.assertEqual(watch_until(res, 'delta'), {'delta': FIRST})
        res.close()  # what the server does when the app stops reading
        (session,) = FakeSession.made
        # Read now, with the model still thinking, and judged after the row: no answer
        # yet, the CLI left running, and its turn still counted.
        mid_turn = (
            DevToolsMessage.objects.filter(role='assistant').exists(),
            session.ended,
            self.free_slots(),
        )
        self.go.set()
        row = self.reply()
        self.assertEqual(roles(), ['user', 'assistant'], 'the reply nobody watched was not saved')
        self.assertEqual(
            (row.content, row.tokens_input, row.tokens_output, row.model_used),
            (f'{FIRST}\n\n{SECOND}', 120, 30, MODEL),
        )
        self.assertEqual(mid_turn, (False, False, subscription_llm.LIMIT - 1))
        self.settle()
        self.assertTrue(session.closed)
        self.assertFalse(session.ended)  # it answered: closed, never killed
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)

    def test_a_turn_on_an_api_key_is_saved_the_same_way(self):
        model = _Model(self.go)
        res = self.send(project=self.keyed(model))
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
        self.assertEqual(watch_until(res, 'status'), {'status': 'Reading notes.txt...'})
        res.close()
        self.assertEqual(roles(), ['user'])
        self.go.set()
        row = self.reply()
        self.assertEqual(roles(), ['user', 'assistant'], 'the reply nobody watched was not saved')
        self.assertEqual((row.content, row.tokens_input, row.tokens_output), (ANSWER, 830, 58))
        self.assertGreater(row.cost_usd, 0)
        self.assertEqual(model.threads, ['varic-chat-turn'] * 2)
        self.assertEqual(FakeSession.made, [])  # its own key, never the subscription

    def test_a_quiet_turn_says_it_is_alive(self):
        # An API-key round is buffered whole, so the stream says nothing while the model
        # thinks: the path the app's silence watchdog used to cut off.
        project = self.keyed(_Model(self.go, wait_s=0.4))
        with patch.object(chat_detach, 'KEEPALIVE_S', 0.05):
            got = frames(self.send(project=project))
        self.assertIn({'keepalive': True}, got[:-1])
        # And it moves nothing: the turn's own frames are the ones it always had, in order.
        said = [f for f in got if f != {'keepalive': True}]
        kinds = [next(iter(f)) for f in said]
        self.assertEqual(kinds, ['conversation_id', 'status', 'delta', 'done'])
        self.assertEqual(said[2], {'delta': ANSWER})
        self.assertIn('done', got[-1])

    def test_a_turn_that_fails_after_the_window_closed_gives_its_slot_back(self):
        self.patched('llm_core.harnesses.claude.session.ClaudeSession', _Paused)
        _Paused.fails = True
        res = self.send()
        watch_until(res, 'delta')
        res.close()
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT - 1)
        with self.assertLogs('varic.devtools', level='ERROR'):
            self.settle()
        (session,) = FakeSession.made
        self.assertTrue(session.ended)
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)
        # The failure is kept beside the question, so reopened the chat still says why.
        self.assertEqual(roles(), ['user', 'error'])
        self.assertEqual(stopped(), [False])

    def test_a_reply_that_cannot_be_saved_ends_with_a_sentence(self):
        store = DevToolsMessage.objects.create

        def locked(**row):
            if row['role'] == DevToolsMessage.Role.ASSISTANT:
                raise RuntimeError('database is locked')
            return store(**row)

        with (
            patch.object(DevToolsMessage.objects, 'create', locked),
            self.assertLogs('varic.chat_detach', level='ERROR'),
        ):
            _named, *got = frames(self.send())
        self.assertEqual(got, [{'delta': 'the answer'}, {'error': chat_detach.UNFINISHED}])
        self.assertEqual(roles(), ['user'])
        self.assertEqual(stopped(), [False], 'a broken turn is not a stopped one')
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)

    def test_a_turn_whose_thread_cannot_start_gives_its_slot_back(self):
        refused = RuntimeError("can't start new thread")
        with (
            patch('devtools.chat_detach.threading.Thread', side_effect=refused),
            self.assertRaises(RuntimeError),
        ):
            self.send()
        self.assertEqual(self.free_slots(), subscription_llm.LIMIT)


@tag('desktop')
class HostedKeepsItsOwnAnswer(TransactionTestCase):
    """A project that does not run on this computer: its Stop says "Stop generation"."""

    def setUp(self):
        _Create.setUp(self)
        self.project = mkproject(owner=User.objects.get(username='me'), name='Cloud')
        give_anthropic(self.project, KEY, validated=True)

    def test_a_hosted_turn_ends_with_the_request(self):
        model = _Model(threading.Event(), wait_s=0)
        client = SimpleNamespace(messages=model)
        with patch('llm_core.vendor_http.anthropic_client', lambda _key: client):
            res = self.client.post(
                f'/api/devtools/chat/stream/?project_id={self.project.id}',
                {'message': 'What is in notes.txt?', 'model': MODEL},
                content_type='application/json',
            )
            self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
            watch_until(res, 'status')
            res.close()
        # The model was asked on the request's own thread, and the turn ended where the
        # request did: the second round was never asked and nothing was saved as an answer.
        self.assertEqual(model.threads, [threading.current_thread().name])
        self.assertEqual(roles(), ['user'])
        self.assertEqual(stopped(), [True], 'hosted, the aborted turn was not kept as stopped')
        self.assertFalse([t for t in threading.enumerate() if t.name in TURN_THREADS])
