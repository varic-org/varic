"""The connect on a server that speaks only the chat-completions wire (docs/private/ENDPOINT_PLAN.md §6).

A plain `vllm serve`, `llama-server`, MLX or LM Studio answers `GET /v1/models` and
`POST /v1/chat/completions` and 404s `/v1/messages`. Such a box used to be refused with a
sentence telling its owner to put a proxy in front of it. It now connects, its wire is
recorded, and `compat` asks its four questions on the wire it speaks.

Run from services/:
    python -m unittest credentials_core.tests.test_second_wire_probe -v
"""

import json
import unittest

import httpx

from .. import bounded, compat, serverprobe
from .test_endpoint_connect import (
    LOCAL_URL,
    MESSAGES_PATH,
    MODELS_PATH,
    SECRET,
    _connect,
    _listing,
    _openai_only,
    _serving,
)

MODEL = 'Qwen3-1.7B-4bit'
CHAT_PATH = serverprobe.CHAT_PATH


def _chat_only(*ids, tools=True, thinking_switch=True, seen=None):
    """Lists `ids`, serves the chat route, 404s the Messages route."""

    def handler(request):
        if seen is not None:
            seen.append(request)
        path = request.url.path
        if path.endswith(MODELS_PATH):
            return httpx.Response(200, json={'data': [{'id': i, 'object': 'model'} for i in ids]})
        if path.endswith(CHAT_PATH):
            body = json.loads(request.content)
            if 'chat_template_kwargs' in body and not thinking_switch:
                return httpx.Response(400, json={'error': 'unknown field chat_template_kwargs'})
            if 'tools' in body:
                message = (
                    {
                        'role': 'assistant',
                        'content': None,
                        'tool_calls': [
                            {
                                'id': 'call_1',
                                'type': 'function',
                                'function': {'name': 'ping', 'arguments': '{"text": "hi"}'},
                            }
                        ],
                    }
                    if tools
                    else {'role': 'assistant', 'content': '{"name": "ping"}'}
                )
                return httpx.Response(
                    200, json={'choices': [{'message': message, 'finish_reason': 'tool_calls'}]}
                )
            return httpx.Response(
                200,
                json={
                    'choices': [
                        {
                            'message': {
                                'role': 'assistant',
                                'content': 'A unit test checks one unit.',
                            },
                            'finish_reason': 'stop',
                        }
                    ],
                    'usage': {'prompt_tokens': 20, 'completion_tokens': 33},
                },
            )
        return httpx.Response(404, json={'detail': 'Not Found'})

    return handler


def _recording(handler):
    """Wrap a fixture so EVERY request it sees is recorded — the shared fixtures record only
    the route they are about, and "the other wire was never dialled" is a claim about the
    requests that did not happen."""
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    return seen, wrapped


def _probe(secret=SECRET, url=LOCAL_URL, model=''):
    return _connect(secret, url, model=model)


def _measured(handler):
    """`compat`'s record for MODEL, asked on the chat wire."""
    with _serving(handler):
        record = compat.measure(
            LOCAL_URL, {}, [MODEL], bounded.deadline(60), wire=serverprobe.WIRE_CHAT
        )
    return record['models'][MODEL]


class AChatOnlyServerConnects(unittest.TestCase):
    def test_it_connects_lists_its_models_and_records_the_wire(self):
        seen = []
        with _serving(_chat_only(MODEL, seen=seen)):
            verdict = _probe()
        self.assertTrue(verdict.ok, verdict.error)
        self.assertEqual(verdict.models, (MODEL,))
        self.assertEqual(verdict.wire, serverprobe.WIRE_CHAT)
        # Only the two WIRE routes: the capability pass POSTs `/api/show` on its own.
        posted = [r.url.path for r in seen if r.url.path.endswith((MESSAGES_PATH, CHAT_PATH))]
        self.assertEqual(posted, [MESSAGES_PATH, CHAT_PATH], 'Messages knocks first')

    def test_a_typed_model_on_a_chat_only_server_connects_too(self):
        """A vendor endpoint with no listing route that speaks only this wire."""

        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                return httpx.Response(404)
            return _chat_only(MODEL)(request)

        with _serving(handler):
            verdict = _probe(model=MODEL)
        self.assertTrue(verdict.ok, verdict.error)
        self.assertEqual(verdict.wire, serverprobe.WIRE_CHAT)


class TheFourQuestionsOnTheChatWire(unittest.TestCase):
    def test_they_are_asked_on_the_chat_route_and_read_its_replies(self):
        seen = []
        entry = _measured(_chat_only(MODEL, seen=seen))
        self.assertEqual(entry['tools'], serverprobe.TOOLS)
        self.assertEqual((entry['needs'], entry['needs_tokens']), (compat.FITS, 33))
        self.assertIn('enable_thinking', entry['accepts'])
        posted = [r.url.path for r in seen if r.method == 'POST']
        self.assertTrue(posted)
        self.assertNotIn(MESSAGES_PATH, posted)

    def test_prose_for_a_tool_call_is_no_tools_on_this_wire_too(self):
        self.assertEqual(_measured(_chat_only(MODEL, tools=False))['tools'], serverprobe.NO_TOOLS)

    def test_a_server_without_the_thinking_switch_records_none(self):
        entry = _measured(_chat_only(MODEL, thinking_switch=False))
        self.assertNotIn('enable_thinking', entry['accepts'])


class TheMessagesWireIsStillFirst(unittest.TestCase):
    def test_a_messages_server_records_that_wire_and_is_never_asked_the_other(self):
        seen, handler = _recording(_listing(MODEL))
        with _serving(handler):
            verdict = _probe()
        self.assertEqual(verdict.wire, serverprobe.WIRE_MESSAGES)
        self.assertEqual([r.url.path for r in seen if r.url.path.endswith(CHAT_PATH)], [])

    def test_a_400_on_messages_is_not_a_reason_to_try_the_other_wire(self):
        """The route exists and dislikes the payload (the reference Ollama says so about an
        embedder). A listed id still passes; the chat route is never dialled."""
        seen, handler = _recording(_listing(MODEL, messages=400))
        with _serving(handler):
            verdict = _probe()
        self.assertTrue(verdict.ok)
        self.assertEqual(verdict.wire, serverprobe.WIRE_MESSAGES)
        self.assertEqual([r.url.path for r in seen if r.url.path.endswith(CHAT_PATH)], [])


class NeitherRouteIsStillRefused(unittest.TestCase):
    def test_the_sentence_names_both_routes_and_the_remedy(self):
        with _serving(_openai_only(MODEL)):
            verdict = _probe()
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, serverprobe.NOT_THE_MESSAGES_API.format(code=404))
        for word in ('/v1/messages', '/v1/chat/completions', 'LiteLLM'):
            self.assertIn(word, verdict.error)


if __name__ == '__main__':
    unittest.main()
