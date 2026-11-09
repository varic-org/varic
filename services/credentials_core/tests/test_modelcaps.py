"""Which of a server's models cannot chat — and, far more important, when we must not say.

Run from services/:
    python -m unittest credentials_core.tests.test_modelcaps -v

THE ASYMMETRY IS THE SUBJECT. Getting an embedding model marked is worth one test; every
other test here is about the other direction, because the failure this module can cause is
strictly worse than the bug it fixes. A model wrongly greyed out is a model its owner can
see, cannot select, and cannot argue with — there is no retry, no Connect button, and the
sentence sounds authoritative. So a server that answers nothing, answers a shape nobody
recognises, hangs, or runs out of the budget must annotate NOTHING.

Hermetic like its siblings: `httpx.Client` is replaced by one driving real httpx through a
`MockTransport`, so the pass's own transport rules — no redirects, a byte cap, a clock —
are answered by httpx's machinery rather than by an assertion that a keyword is spelled.
The fixture below is the LIVE Ollama this feature was built against (`qwen2.5-coder:7b`, `qwen3:8b`, `nomic-embed-text:latest`), with the bodies that
machine actually returned on 2026-09-14.
"""

import unittest
from contextlib import contextmanager
from unittest.mock import patch

import httpx

from ..bounded import deadline
from ..modelcaps import BUDGET_S, embedding_models

URL = 'http://localhost:11434'
HEADERS = {'anthropic-version': '2023-06-01'}

CHAT_A = 'qwen2.5-coder:7b'
CHAT_B = 'qwen3:8b'
EMBED = 'nomic-embed-text:latest'
SERVED = (CHAT_A, CHAT_B, EMBED)

#: Verbatim from the live box: `POST /api/show` on each of the three.
OLLAMA_CAPS = {
    CHAT_A: ['completion', 'tools', 'insert'],
    CHAT_B: ['completion', 'tools', 'insert'],
    EMBED: ['embedding'],
}


def _soon():
    """The deadline a caller hands in. The connect check passes the one clock the run started."""
    return deadline(BUDGET_S)


@contextmanager
def _serving(handler, seen=None):
    """Patch the CLIENT, not the verbs: every call this package makes to a server it does
    not run goes through `bounded`, which streams rather than reading a body whole."""

    def record(request):
        if seen is not None:
            seen.append((request.method, str(request.url)))
        return handler(request)

    real = httpx.Client

    def client(*args, **kwargs):
        kwargs['transport'] = httpx.MockTransport(record)
        return real(*args, **kwargs)

    with patch('httpx.Client', client):
        yield


def _ollama(caps=None, status=200):
    """A box that speaks Ollama: 404 on LM Studio's listing, `capabilities` on `/api/show`."""
    caps = OLLAMA_CAPS if caps is None else caps

    def handler(request):
        if request.url.path != '/api/show':
            return httpx.Response(404)
        model = _body(request).get('model')
        if model not in caps:
            return httpx.Response(404)
        return httpx.Response(status, json={'capabilities': caps[model]})

    return handler


def _lmstudio(types):
    """A box that speaks LM Studio: its native listing types every model in one answer."""

    def handler(request):
        if request.url.path != '/api/v0/models':
            return httpx.Response(404)
        rows = [{'id': i, 'object': 'model', 'type': t} for i, t in types.items()]
        return httpx.Response(200, json={'object': 'list', 'data': rows})

    return handler


def _body(request):
    import json as _json

    return _json.loads(request.content or b'{}')


def _silent(request):
    """Everything 404s — vLLM, llama.cpp, LiteLLM, and anything else in this family."""
    return httpx.Response(404)


class AServerThatSaysItEmbedsIsBelieved(unittest.TestCase):
    def test_ollama_names_the_embedding_model_and_only_that_one(self):
        with _serving(_ollama()):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), (EMBED,))

    def test_lm_studio_types_the_whole_box_in_one_answer(self):
        """A machine may hold EXACTLY ONE model and have it be an embedding one,
        which is the case that produced a picker with a single row that failed."""
        with _serving(_lmstudio({EMBED: 'embeddings'})):
            self.assertEqual(embedding_models(URL, HEADERS, (EMBED,), _soon()), (EMBED,))

    def test_the_answer_keeps_the_order_the_server_listed(self):
        caps = {CHAT_A: ['completion'], CHAT_B: ['embedding'], EMBED: ['embedding']}
        with _serving(_ollama(caps)):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), (CHAT_B, EMBED))

    def test_lm_studio_is_asked_first_and_ollama_is_not_asked_at_all(self):
        """One request settles a whole LM Studio box. Falling through to the per-model route
        anyway would pay N requests for an answer already in hand."""
        seen = []
        with _serving(_lmstudio({CHAT_A: 'llm', EMBED: 'embeddings'}), seen=seen):
            embedding_models(URL, HEADERS, (CHAT_A, EMBED), _soon())
        self.assertEqual(seen, [('GET', f'{URL}/api/v0/models')])


class UnknownIsSelectable(unittest.TestCase):
    """Every case here must answer `()`. An empty answer means nothing said no, and every
    reader downstream treats a model it cannot name as fine to pick."""

    def test_a_server_with_neither_route_annotates_nothing(self):
        with _serving(_silent):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), ())

    def test_a_server_that_stops_answering_partway_keeps_the_rest_selectable(self):
        """The budget, a crash, a restart — whatever ends the pass, the models it never
        reached are unknown, and unknown is selectable."""
        caps = {CHAT_A: ['completion']}  # the other two 404
        with _serving(_ollama(caps)):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), ())

    def test_a_transport_failure_is_not_an_accusation(self):
        def boom(request):
            raise httpx.ConnectError('connection refused')

        with _serving(boom):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), ())

    def test_bodies_nobody_recognises_annotate_nothing(self):
        bodies = {
            'a login page': httpx.Response(200, text='<html>Sign in</html>'),
            'valid json, wrong shape': httpx.Response(200, json={'models': ['a']}),
            'a bare list': httpx.Response(200, json=[{'id': EMBED, 'type': 'embeddings'}]),
            'capabilities of the wrong type': httpx.Response(
                200, json={'capabilities': 'embedding'}
            ),
            'no capabilities at all': httpx.Response(200, json={'model_info': {}}),
        }
        for label, response in bodies.items():
            with self.subTest(label), _serving(lambda request, r=response: r):
                self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), ())

    def test_an_untyped_listing_on_lm_studios_path_falls_through_rather_than_deciding(self):
        """Some other server answering that path with rows carrying no `type` has said
        nothing about anything — reading it as "nothing embeds" would end the pass on a
        misidentification, and the Ollama route next door may still know."""

        def handler(request):
            if request.url.path == '/api/v0/models':
                return httpx.Response(200, json={'data': [{'id': EMBED}, {'id': CHAT_A}]})
            return _ollama()(request)

        with _serving(handler):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), (EMBED,))

    def test_a_model_that_embeds_AND_completes_can_still_chat(self):
        """The claim is "this one cannot hold a conversation", and a server listing
        `completion` beside `embedding` has already refuted it."""
        caps = {CHAT_A: ['completion', 'embedding'], CHAT_B: ['completion'], EMBED: ['embedding']}
        with _serving(_ollama(caps)):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, _soon()), (EMBED,))

    def test_a_caller_whose_budget_is_already_spent_is_asked_nothing_more(self):
        """The deadline is the CALLER'S, not this pass's own. Starting a fresh 8 seconds
        after the connect probe had spent its budget would hold a request thread for the sum
        of two budgets nobody added up — and this route costs one request PER MODEL."""
        seen = []
        with _serving(_ollama(), seen=seen):
            self.assertEqual(embedding_models(URL, HEADERS, SERVED, deadline(-1)), ())
        self.assertEqual(seen, [])

    def test_nothing_served_asks_the_server_nothing(self):
        seen = []
        with _serving(_silent, seen=seen):
            self.assertEqual(embedding_models(URL, HEADERS, (), _soon()), ())
            self.assertEqual(embedding_models(URL, HEADERS, ('', None), _soon()), ())
        self.assertEqual(seen, [])


class NoNameMatchingAnywhere(unittest.TestCase):
    """The one rule a shortcut would silently break. `embed` in an id is a coincidence: a
    fine-tune can carry the word and chat perfectly, and a model renamed on someone's box
    carries nothing at all. Only the server's own answer decides."""

    def test_a_model_whose_name_says_embed_but_whose_server_says_completion_is_selectable(self):
        caps = {'text-embedding-router:7b': ['completion', 'tools']}
        with _serving(_ollama(caps)):
            self.assertEqual(
                embedding_models(URL, HEADERS, ('text-embedding-router:7b',), _soon()), ()
            )

    def test_a_model_whose_name_says_nothing_is_marked_when_the_server_says_embedding(self):
        caps = {'mymodel:latest': ['embedding']}
        with _serving(_ollama(caps)):
            self.assertEqual(
                embedding_models(URL, HEADERS, ('mymodel:latest',), _soon()),
                ('mymodel:latest',),
            )


class TheProbeCarriesTheConnectionsOwnHeaders(unittest.TestCase):
    def test_the_key_reaches_the_capability_routes_too(self):
        """A server that guards `/v1/models` guards these as well; sending the probe's
        headers is what keeps the pass working on a box started with a key."""
        seen = []

        def handler(request):
            seen.append(request.headers)
            return _ollama()(request)

        with _serving(handler):
            embedding_models(
                URL, {'x-api-key': 'k', 'Authorization': 'Bearer k'}, (EMBED,), _soon()
            )
        self.assertTrue(seen)
        self.assertEqual(seen[-1]['x-api-key'], 'k')


if __name__ == '__main__':
    unittest.main()
