"""A server that cannot list its models is still a server, and the refusal says the real thing.

Run from services/:
    python -m unittest credentials_core.tests.test_serverprobe_unlisted -v

THE FINDING, MEASURED ON REAL HOSTS. `serverprobe.ask` opened with `GET /v1/models` and read
any non-200 as a hard refusal that blamed the address. Vendor Anthropic-compatible endpoints
serve `/v1/messages` AND NOTHING ELSE, and the two routes answer differently on the same host:

    GET https://api.moonshot.ai/anthropic/v1/models  -> 404 {"error":"url.not_found"}
    GET https://api.moonshot.ai/v1/models            -> 401 (the route exists, the key does not)

DeepSeek documents `https://api.deepseek.com/anthropic` with `messages` only and full tool
support; GLM's `https://api.z.ai/api/anthropic` answers a catch-all 200 with no real listing.
So the three likeliest hosted open-weight providers could not be connected at all, under a
sentence telling their owner to fix an address that was already correct.

A FOURTH FILE because `test_serverprobe.py` is at 428 of the 500-line ceiling, and the seam is
real: that file is about the calls the probe MAKES, this one is about the branch where the
first of them is not there. The fixtures it shares come from `test_endpoint_connect.py`, for
the reason stated there — two fixtures for one server shape is the defect, not the economy.

Hermetic: `httpx.Client` is patched to drive real httpx through a `MockTransport`.
"""

import json
import unittest

import httpx

from .. import serverprobe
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

#: What a user types when the server will not say. The vendors' own ids, so the test reads
#: like the case it is about.
NAMED = 'kimi-k2-0905-preview'


def _probe(secret=SECRET, url=LOCAL_URL, model=''):
    return _connect(secret, url, model=model)


def _messages_only(*, listing=404, tools=True, known=None, unknown_status=404):
    """THE SHAPE THIS FILE IS ABOUT: `/v1/messages` works, `/v1/models` is not a route.

    The mirror image of `_openai_only` next door, and the two together are the whole reason
    discovery cannot be a precondition: one server has the listing and not the wire, the
    other has the wire and not the listing, and both are real.

    `known` is the model id this server actually holds, defaulting to "whatever you ask for" —
    a vendor endpoint answers for its own catalogue and refuses a name it has never heard of,
    which is the one ambiguity a user-supplied id introduces. `unknown_status` is HOW it
    refuses, and the answer is "it depends on the server": a live LiteLLM in front of an
    open-weight model answers 400 for an id it does not serve, Moonshot 404s an absent route.
    """

    def handler(request):
        if request.url.path.endswith(MODELS_PATH):
            return httpx.Response(listing, json={'error': 'url.not_found'})
        if not request.url.path.endswith(MESSAGES_PATH):
            return httpx.Response(404)
        if known is not None and json.loads(request.content).get('model') != known:
            return httpx.Response(unknown_status, json={'error': 'model_not_found'})
        if tools and b'"tools"' in request.content:
            return httpx.Response(
                200,
                json={
                    'content': [{'type': 'tool_use', 'id': 't1', 'name': 'ping', 'input': {}}],
                    'stop_reason': 'tool_use',
                },
            )
        return httpx.Response(200, json={'content': [{'type': 'text', 'text': 'ok'}]})

    return handler


class AServerThatListsNothingConnectsOnANamedModel(unittest.TestCase):
    """The positive half, and the one that was structurally unreachable before."""

    def test_a_named_model_is_enough_to_connect_a_server_with_no_listing(self):
        with _serving(_messages_only()):
            verdict = _probe(model=NAMED)
        self.assertTrue(verdict.ok, verdict.error)

    def test_the_named_model_becomes_the_stored_list_of_one(self):
        """There is no other source. The list is the whole reason nobody types a model id;
        when the server refuses to produce one, what the user typed IS the list."""
        with _serving(_messages_only()):
            verdict = _probe(model=NAMED)
        self.assertEqual(verdict.models, (NAMED,))

    def test_the_wire_check_asks_about_the_model_the_user_named(self):
        seen = []

        def handler(request):
            seen.append(request)
            return _messages_only()(request)

        with _serving(handler):
            self.assertTrue(_probe(model=NAMED).ok)
        posts = [r for r in seen if r.url.path.endswith(MESSAGES_PATH)]
        self.assertTrue(posts)
        self.assertEqual(json.loads(posts[0].content)['model'], NAMED)

    def test_a_405_at_the_listing_route_is_the_same_answer_as_a_404(self):
        """Some servers route the path and reject the verb. Same fact: no list here."""
        with _serving(_messages_only(listing=405)):
            self.assertTrue(_probe(model=NAMED).ok)


class WithNoListAndNoNameTheRefusalSaysWhichOneIsMissing(unittest.TestCase):
    """The sentence is the defect. "Check the address is the server root" sent people to fix
    something that was not broken — the address was right and the route simply is not there."""

    def test_it_refuses(self):
        with _serving(_messages_only()):
            self.assertFalse(_probe().ok)

    def test_the_sentence_asks_for_a_model_name(self):
        with _serving(_messages_only()):
            error = _probe().error
        self.assertEqual(error, serverprobe.NO_LISTING_NO_MODEL.format(code=404))
        self.assertIn('model', error.lower())

    def test_the_sentence_does_not_send_anyone_back_to_the_address(self):
        """The one thing it must never say. The address is correct; that is the whole point."""
        with _serving(_messages_only()):
            error = _probe().error
        self.assertNotIn('address', error.lower())
        self.assertNotEqual(error, serverprobe.SERVER_NOT_SERVING.format(code=404))

    def test_it_reaches_the_user_through_sanitize_error_intact(self):
        """PINNED AS A PROPERTY, never as the string. `runtime/scrub.sanitize_error` collapses
        anything over 200 chars or carrying a leaky word into "AI service error", so a
        refusal that fails either test arrives at chat as no reason at all. What is fixed is
        the length and the vocabulary; the wording is free to improve.

        `test_chat_vendor_loop_tools.py` pins its own sentence exactly this way.
        """
        from llm_core.runtime.scrub import sanitize_error

        for sentence in (
            serverprobe.NO_LISTING_NO_MODEL.format(code=404),
            serverprobe.MESSAGES_OR_MODEL_MISSING.format(code=404),
        ):
            with self.subTest(sentence):
                self.assertLess(len(sentence), 200)
                self.assertEqual(sanitize_error(ValueError(sentence)), sentence)

    def test_nothing_the_silent_server_said_reaches_the_published_sentence(self):
        shout = 'INTERNAL: db_password=hunter2'

        def handler(request):
            if request.url.path.endswith(MODELS_PATH):
                return httpx.Response(404, json={'detail': shout})
            return httpx.Response(200, json={'content': [{'type': 'text', 'text': 'ok'}]})

        with _serving(handler):
            error = _probe().error
        self.assertNotIn('hunter2', error)
        self.assertNotIn(SECRET, error)

    def test_the_refusal_is_flagged_so_the_form_can_offer_the_field(self):
        """A FIELD, not a phrase inside the sentence. A screen can only grow a control for a
        distinction it can SEE, and parsing the sentence back out would put the classifier in
        the reader — `Verdict.expired`'s rule, one question over."""
        with _serving(_messages_only()):
            self.assertTrue(_probe().needs_model)

    def test_no_other_refusal_carries_the_flag(self):
        with _serving(_listing(status=401)):
            self.assertFalse(_probe().needs_model)
        with _serving(_listing()):
            self.assertFalse(_probe().needs_model)


class EveryRefUSALThatWasRightStaysRight(unittest.TestCase):
    """The narrow widening. 404/405 mean the route is absent; nothing else does, and reading
    a 401 as "no list here" would connect a server that rejected the key."""

    def test_a_key_problem_at_the_listing_route_is_still_a_key_problem(self):
        for status in (401, 403):
            with self.subTest(status), _serving(_listing(status=status)):
                verdict = _probe(model=NAMED)
                self.assertFalse(verdict.ok)
                self.assertEqual(verdict.error, serverprobe.SERVER_REJECTED_KEY.format(code=status))
                self.assertFalse(verdict.needs_model)

    def test_a_server_error_at_the_listing_route_still_blames_nothing_but_itself(self):
        with _serving(_listing(status=500)):
            verdict = _probe(model=NAMED)
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, serverprobe.SERVER_NOT_SERVING.format(code=500))

    def test_a_body_that_is_not_a_model_list_is_still_something_in_front_of_the_server(self):
        with _serving(lambda request: httpx.Response(200, text='<html>login</html>')):
            self.assertEqual(_probe(model=NAMED).error, serverprobe.NOT_A_MODEL_LIST)

    def test_a_server_that_lists_nothing_at_all_still_says_so(self):
        """200 with an empty list is a reachable server with no model loaded — a different
        fact from a listing route that is not there, with a different remedy."""
        with _serving(_listing()):
            self.assertEqual(_probe(model=NAMED).error, serverprobe.NO_MODELS_LISTED)


class AServerThatListsAnswersForItsOwnList(unittest.TestCase):
    def test_a_named_model_the_server_does_not_list_is_refused(self):
        """A typed name the listing does not hold would test green and fail every turn."""
        with _serving(_listing('qwen3:8b', 'llama3.3:70b')):
            verdict = _probe(model='something-the-user-guessed')
        self.assertFalse(verdict.ok)
        self.assertIn('something-the-user-guessed', verdict.error)

    def test_with_no_name_the_wire_check_asks_about_the_servers_own_first_id(self):
        """What makes the protocol refusal safe to name a protocol: a 404 answered for an id
        the server itself listed cannot mean "no such model"."""
        seen = []

        def handler(request):
            seen.append(request)
            return _listing('qwen3:8b', 'llama3.3:70b')(request)

        with _serving(handler):
            self.assertTrue(_probe().ok)
        posts = [r for r in seen if r.url.path.endswith(MESSAGES_PATH)]
        self.assertEqual(json.loads(posts[0].content)['model'], 'qwen3:8b')


class A404OnATYPEDModelIsTwoThingsAndTheSentenceSaysBoth(unittest.TestCase):
    """The ambiguity a user-supplied id introduces, and the one place it matters.

    `NOT_THE_MESSAGES_API` is safe only because the id came off the server's own listing. With
    no listing the id came from a person, so a 404 at `/v1/messages` is EITHER no such route
    OR no such model — and telling someone to put LiteLLM in front of a vendor endpoint that
    speaks this wire perfectly, because they mistyped a model name, is the same class of
    wrong answer this whole change exists to delete.
    """

    def test_a_typed_model_the_server_does_not_hold_names_the_model_too(self):
        with _serving(_messages_only(known='kimi-k2-0905-preview')):
            verdict = _probe(model='kimi-k2-typo')
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, serverprobe.MESSAGES_OR_MODEL_MISSING.format(code=404))
        self.assertIn('model name', verdict.error.lower())

    def test_a_400_IS_A_REFUSAL_HERE_where_it_passes_for_a_server_that_listed(self):
        """FOUND BY RUNNING IT, against a real LiteLLM behind a real vendor-shaped socket:
        an id that box does not serve comes back 400, not 404. The old rule passed every 400
        — correctly, for a LISTED id, where the route exists and the payload is merely
        disliked (Ollama answers exactly that for an embedding model). With nothing listed
        the model name is the ONLY thing in that request anybody typed, and the list has no
        second entry to fall back to, so passing it stored a connection that tests green and
        fails every single turn. That is the silent success this branch has now fixed four
        times."""
        with _serving(_messages_only(known='gpt-oss-120b', unknown_status=400)):
            verdict = _probe(model='no-such-model-xyz')
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, serverprobe.MESSAGES_OR_MODEL_MISSING.format(code=400))

    def test_a_400_still_passes_for_a_server_that_listed_the_id_itself(self):
        """Unchanged where it was always right. The id came off the server's own listing, so
        a 400 is the route disliking the payload — and refusing would take a working server
        off every user whose first listed model happens to be an embedder."""
        with _serving(_listing('nomic-embed-text:latest', messages=400)):
            self.assertTrue(_probe().ok)

    def test_the_server_being_BUSY_is_still_not_a_verdict_about_the_name(self):
        """A 5xx is the box having a bad day, and a cold model loading is the commonest slow
        case on a laptop. Neither is evidence about a model id, so neither refuses — the
        "every ambiguous answer passes" rule, which the 4xx above is not."""
        with _serving(_messages_only(known='gpt-oss-120b', unknown_status=503)):
            self.assertTrue(_probe(model='anything').ok)

    def test_it_does_not_tell_a_working_vendor_endpoint_to_install_a_proxy(self):
        with _serving(_messages_only(known='kimi-k2-0905-preview')):
            error = _probe(model='kimi-k2-typo').error
        self.assertNotIn('LiteLLM', error)

    def test_a_listed_id_that_404s_still_gets_the_protocol_sentence(self):
        """Unchanged where it was always right: the server listed the id, so the only thing
        left to be missing is the route."""
        with _serving(_openai_only('qwen3:8b')):
            self.assertEqual(
                _probe().error,
                serverprobe.NOT_THE_MESSAGES_API.format(code=404),
            )


if __name__ == '__main__':
    unittest.main()
