"""Your server, connected — the four connection checks Test server runs first (`c_connect`).

Run from services/:
    python -m unittest credentials_core.tests.test_endpoint_connect -v

`_connect` runs exactly what the engine runs before any other check: the URL guard on the
plane's kind, then `serverprobe.connect` + `serverprobe._serves` through `c_connect`. Its
siblings (`test_serverprobe*`, `test_second_wire_probe`) import the fixtures from here — two
fixtures for one server shape is the defect, not the economy.

Hermetic: `httpx.Client` is replaced by one driving REAL httpx through a `MockTransport`, so
the redirect behaviour is answered by httpx's own machinery. The one test that needs DNS
patches the resolver; nothing here touches the network and no secret is real.

THE DEFAULT FIXTURE SERVES BOTH ROUTES, because a connect asks two questions: what do you
serve, and do you speak a wire we send. `_openai_only` lists models and serves no inference
route at all.
"""

import socket
import unittest
from contextlib import contextmanager
from typing import NamedTuple
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from .. import checks, private_reach, urlguard
from ..checks import c_connect
from ..checks.result import FAILED
from ..registry import (
    CLOUD,
    ENDPOINT,
    ENDPOINT_SERVER_CLOUD,
    ENDPOINT_SERVER_LOCAL,
    LOCAL,
    kind_for,
)

#: The one path a plain OpenAI-compatible server answers. Spelled here so the fixture can
#: 404 the capability routes the way such a server really does.
MODELS_PATH = '/v1/models'
#: The Messages wire, the first route the wire check knocks on.
MESSAGES_PATH = '/v1/messages'

SECRET = 'the-user-started-llama-server-with-this'
LOCAL_URL = 'http://localhost:11434'
PUBLIC_URL = 'https://gpu-01.acme.example'


def _private(host):
    """The private-network refusals that name `host` (R797): which one is `private_reach`'s."""
    return {private_reach.refusal(code, host) for code in private_reach.COPY}


class Connected(NamedTuple):
    ok: bool
    error: str
    models: tuple
    embedding_models: tuple
    needs_model: bool
    wire: str
    model: str


def _connect(secret=SECRET, url=LOCAL_URL, *, model='', private_ok=True):
    """The connection checks for this address, read as one answer."""
    ctx = checks.Ctx(url, secret, private_ok=private_ok, kit=checks.plain(), model=model)
    ctx.refusal, _ = urlguard.judge(ctx.base_url, private_ok=private_ok)
    rows = c_connect._conversation(ctx)
    failed = next((r for r in rows.values() if r.status == FAILED), None)
    return Connected(
        failed is None,
        failed.reason if failed else '',
        tuple(ctx.models),
        tuple(ctx.embedders),
        ctx.needs_model,
        ctx.wire,
        ctx.model,
    )


@contextmanager
def _serving(handler):
    """Patch the CLIENT, not the verbs.

    Every request goes through `bounded`, which streams the body behind a byte cap and a
    shared clock — so the seam a test can stand at is the client itself. Patching it also
    means an unlisted verb cannot escape to the network: this suite's fixture address is
    `http://localhost:11434`, the very port a developer's own Ollama publishes on.
    """

    real = httpx.Client

    def client(*args, **kwargs):
        kwargs['transport'] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    with patch('httpx.Client', client):
        yield


def _listing(*ids, status=200, seen=None, messages=200, tools=True):
    """A server that lists `ids` AND speaks the Messages API — the LiteLLM shape.

    It answers exactly the two routes a connect asks about and 404s everything else, which
    is what keeps `seen` a record of the DISCOVERY call and lets the capability pass find
    nothing (a plain server has no `/api/show`, and that must annotate nothing).

    `tools` is whether a request carrying a `tools` key comes back as a `tool_use` BLOCK
    (a server that translates tool calls) or as the model's raw text (one whose shim does
    not).
    """

    def handler(request):
        if request.url.path.endswith(MESSAGES_PATH):
            if tools and b'"tools"' in request.content:
                return httpx.Response(
                    messages,
                    json={
                        'content': [{'type': 'tool_use', 'id': 't1', 'name': 'ping', 'input': {}}],
                        'stop_reason': 'tool_use',
                    },
                )
            return httpx.Response(messages, json={'content': [{'type': 'text', 'text': 'ok'}]})
        if not request.url.path.endswith(MODELS_PATH):
            return httpx.Response(404)
        if seen is not None:
            seen.append(request)
        body = {'object': 'list', 'data': [{'id': i, 'object': 'model'} for i in ids]}
        return httpx.Response(status, json=body)

    return handler


def _openai_only(*ids, seen=None):
    """`GET /v1/models` answers and every inference route 404s: a server that lists models
    and speaks neither wire."""

    def handler(request):
        if seen is not None:
            seen.append(request)
        if request.url.path.endswith(MODELS_PATH):
            body = {'object': 'list', 'data': [{'id': i, 'object': 'model'} for i in ids]}
            return httpx.Response(200, json=body)
        return httpx.Response(404, json={'detail': 'Not Found'})

    return handler


def _never(request):
    raise AssertionError(f'a refused address must not be requested: {request.url}')


def _resolving(*ips):
    """Patch the resolver. A hostname is only as safe as what it RESOLVES to, so the guard
    asks DNS — and a test that could not lie about DNS could not prove that it does."""

    def getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, port or 0)) for ip in ips]

    return patch('socket.getaddrinfo', getaddrinfo)


class TheConnectIsAlsoTheModelDiscoveryCall(unittest.TestCase):
    """The user never types a model id, because the same call that proves the server
    answers is the call that lists what it serves."""

    def test_a_working_server_comes_back_with_its_models_in_order(self):
        with _serving(_listing('qwen2.5-coder-32b', 'llama-3.3-70b')):
            found = _connect()
        self.assertTrue(found.ok, found.error)
        self.assertEqual(found.models, ('qwen2.5-coder-32b', 'llama-3.3-70b'))

    def test_it_asks_the_server_root_for_v1_models_however_the_url_was_typed(self):
        seen = []
        for typed in (LOCAL_URL, f'{LOCAL_URL}/', f'  {LOCAL_URL}  '):
            with self.subTest(typed), _serving(_listing('m', seen=seen)):
                self.assertTrue(_connect('', typed).ok)
        self.assertEqual([str(r.url) for r in seen], [f'{LOCAL_URL}/v1/models'] * 3)

    def test_a_server_with_no_capability_route_annotates_nothing(self):
        """UNKNOWN IS SELECTABLE: vLLM, llama.cpp and LiteLLM serve the model list and
        neither capability route, which is not evidence any of their models is broken."""
        with _serving(_listing('qwen2.5-coder-32b', 'llama-3.3-70b')):
            found = _connect()
        self.assertTrue(found.ok, found.error)
        self.assertEqual(found.embedding_models, ())

    def test_a_reachable_server_with_nothing_loaded_says_so(self):
        with _serving(_listing()):
            found = _connect('')
        self.assertFalse(found.ok)
        self.assertIn('lists no models', found.error)

    def test_a_body_that_is_not_a_model_list_is_a_named_failure_and_not_a_traceback(self):
        bodies = {
            'a login page': httpx.Response(200, text='<html>Sign in</html>'),
            'valid json, wrong shape': httpx.Response(200, json={'models': ['a']}),
            'a bare list': httpx.Response(200, json=[{'id': 'a'}]),
            'data of the wrong type': httpx.Response(200, json={'data': {'id': 'a'}}),
        }
        for label, response in bodies.items():
            with self.subTest(label), _serving(lambda request, r=response: r):
                found = _connect('')
            self.assertFalse(found.ok)
            self.assertIn('model list', found.error)

    def test_an_entry_with_no_usable_id_is_dropped_rather_than_crashing(self):
        body = {'data': [{'id': 'good'}, {'object': 'model'}, {'id': ''}, {'id': 7}, 'nope']}
        with _serving(lambda request: httpx.Response(200, json=body)):
            found = _connect('')
        self.assertEqual(found.models, ('good',))

    def test_an_unreachable_server_is_a_refusal_and_not_an_exception(self):
        def boom(request):
            raise httpx.ConnectError('connection refused')

        with _serving(boom):
            found = _connect('')
        self.assertFalse(found.ok)
        self.assertEqual(found.error, urlguard.UNREACHABLE.format(name='ConnectError'))


class TheKeyIsOptionalAndTravelsInBothHeaders(unittest.TestCase):
    """`llm_core/providers/endpoint.py::_wire` is the spec: the servers disagree about which
    header they read, and a llama-server started without --api-key wants neither."""

    def _headers(self, secret):
        seen = []
        with _serving(_listing('m', seen=seen)):
            found = _connect(secret)
        self.assertTrue(found.ok, found.error)
        return seen[0].headers

    def test_a_key_is_sent_under_both_spellings(self):
        headers = self._headers(SECRET)
        self.assertEqual(headers['x-api-key'], SECRET)
        self.assertEqual(headers['authorization'], f'Bearer {SECRET}')

    def test_no_key_means_no_auth_header_at_all_and_not_an_empty_one(self):
        """An empty header is a 401 on some of these servers rather than the no-op it looks
        like, which would report a working keyless server as rejecting its own key."""
        headers = self._headers('')
        self.assertNotIn('x-api-key', headers)
        self.assertNotIn('authorization', headers)

    def test_the_messages_api_version_is_sent_either_way(self):
        for secret in (SECRET, ''):
            with self.subTest(bool(secret)):
                self.assertEqual(self._headers(secret)['anthropic-version'], '2023-06-01')

    def test_an_absent_secret_reaches_the_server(self):
        """A server started without --api-key is a supported, normal configuration, so an
        absent key must reach the server — the only thing that can say one is needed."""
        for secret in ('', '   ', None):
            with self.subTest(repr(secret)), _serving(_listing('m')):
                found = _connect(secret)
            self.assertTrue(found.ok, found.error)

    def test_a_server_that_wants_a_key_says_so_when_none_was_given(self):
        for status in (401, 403):
            with self.subTest(status), _serving(_listing(status=status)):
                found = _connect('')
            self.assertFalse(found.ok)
            self.assertIn('asked for a key', found.error)
            self.assertIn(str(status), found.error)

    def test_a_rejected_key_offers_a_different_fix_than_a_missing_one(self):
        for status in (401, 403):
            with self.subTest(status), _serving(_listing(status=status)):
                found = _connect(SECRET)
            self.assertFalse(found.ok)
            self.assertIn('rejected', found.error)

    def test_any_other_status_names_the_code_rather_than_guessing(self):
        with _serving(_listing(status=500)):
            found = _connect(SECRET)
        self.assertFalse(found.ok)
        self.assertIn('500', found.error)


class NothingFromTheUsersServerReachesTheRefusal(unittest.TestCase):
    """A refusal is shown to the browser and kept on the saved connection. This conversation
    talks to an arbitrary host the user named, so only a status code and a fixed sentence
    may reach it."""

    def test_a_server_body_never_reaches_the_refusal(self):
        shout = 'INTERNAL stack trace: db_password=hunter2'
        cases = {
            'a 500 that explains itself': httpx.Response(500, text=shout),
            'a 401 that explains itself': httpx.Response(401, json={'error': shout}),
            'a 200 of the wrong shape': httpx.Response(200, json={'error': shout}),
        }
        for label, response in cases.items():
            with self.subTest(label), _serving(lambda request, r=response: r):
                found = _connect(SECRET)
            self.assertFalse(found.ok)
            self.assertNotIn('hunter2', found.error)
            self.assertNotIn(SECRET, found.error)

    def test_a_transport_error_quoting_the_header_is_named_by_its_class_only(self):
        """httpx quotes the request in its error text — the key with it."""

        def raiser(request):
            raise httpx.ConnectError(f"proxy refused b'Authorization: Bearer {SECRET}'")

        with _serving(raiser):
            found = _connect(SECRET)
        self.assertEqual(found.error, urlguard.UNREACHABLE.format(name='ConnectError'))


class TheCloudPlaneRefusesWhatItMustNotReach(unittest.TestCase):
    """A varic server asked to call an address only it can see is SSRF, and that surface does
    not exist anywhere else in the product. The refusal is a property of the KIND."""

    def _refused(self, url):
        with _serving(_never):
            return _connect(SECRET, url, private_ok=False)

    def test_plain_http_is_refused_before_anything_leaves_the_process(self):
        found = self._refused('http://gpu-01.acme.example')
        self.assertFalse(found.ok)
        self.assertIn('https', found.error)

    def test_an_address_only_this_server_can_see_is_refused(self):
        for url in (
            'https://127.0.0.1:8000',
            'https://localhost:8000',
            'https://169.254.169.254',
            'https://10.0.0.5',
            'https://192.168.1.50',
            'https://172.16.4.4',
            'https://[::1]:8000',
            'https://0.0.0.0',
        ):
            with self.subTest(url):
                found = self._refused(url)
            self.assertFalse(found.ok, url)
            self.assertIn(found.error, _private(urlsplit(url).hostname))

    def test_a_hostname_that_RESOLVES_private_is_refused_too(self):
        """`metadata.evil.example` is a public name whose A record is 169.254.169.254. The
        literal passes every textual test, so the guard resolves it and judges the ADDRESS."""
        for ip in ('169.254.169.254', '127.0.0.1', '10.1.2.3'):
            with self.subTest(ip), _resolving(ip):
                found = self._refused(PUBLIC_URL)
            self.assertFalse(found.ok)
            self.assertIn(found.error, _private('gpu-01.acme.example'))

    def test_one_private_answer_among_several_is_enough_to_refuse(self):
        with _resolving('93.184.216.34', '169.254.169.254'):
            self.assertIn(self._refused(PUBLIC_URL).error, _private('gpu-01.acme.example'))

    def test_a_hostname_that_does_not_resolve_is_a_named_failure(self):
        with patch('socket.getaddrinfo', side_effect=socket.gaierror('no such host')):
            found = self._refused(PUBLIC_URL)
        self.assertFalse(found.ok)
        self.assertEqual(found.error, urlguard.UNRESOLVABLE)

    def test_a_public_https_server_is_connected_normally(self):
        with _resolving('93.184.216.34'), _serving(_listing('qwen2.5-coder-32b')):
            found = _connect(SECRET, PUBLIC_URL, private_ok=False)
        self.assertTrue(found.ok, found.error)
        self.assertEqual(found.models, ('qwen2.5-coder-32b',))

    def test_a_redirect_towards_a_private_address_is_not_followed(self):
        """The guard judges the URL it was GIVEN. A server answering 302 to 169.254.169.254
        would walk straight past it, so nothing here follows a redirect."""
        seen = []

        def handler(request):
            seen.append(str(request.url))
            return httpx.Response(302, headers={'Location': 'http://169.254.169.254/latest'})

        with _resolving('93.184.216.34'), _serving(handler):
            found = _connect(SECRET, PUBLIC_URL, private_ok=False)
        self.assertFalse(found.ok)
        self.assertIn('302', found.error)
        self.assertEqual(seen, [f'{PUBLIC_URL}/v1/models'])


class TheLocalPlaneAllowsTheMachineItRunsOn(unittest.TestCase):
    """Loopback IS the feature here: Ollama and LM Studio publish on localhost, and a laptop
    reaching its own port is not reaching anything it was not already holding."""

    def test_loopback_and_lan_addresses_are_connected(self):
        for url in (
            'http://localhost:11434',
            'http://127.0.0.1:1234',
            'http://192.168.1.50:8000',
            'http://[::1]:8080',
            'https://gpu-01.acme.example',
        ):
            with self.subTest(url), _serving(_listing('m')):
                found = _connect('', url)
            self.assertTrue(found.ok, f'{url}: {found.error}')

    def test_the_local_plane_never_needs_a_resolver(self):
        """DNS is the cloud guard's tool: paying a lookup on every local check would make an
        offline machine fail for its own running server."""
        with patch('socket.getaddrinfo', side_effect=AssertionError('no lookup here')):
            with _serving(_listing('m')):
                self.assertTrue(_connect('').ok)


class WhatIsRefusedOnEitherPlane(unittest.TestCase):
    def test_no_address_at_all_asks_for_one(self):
        for private_ok in (True, False):
            with self.subTest(private_ok=private_ok), _serving(_never):
                found = _connect(SECRET, '', private_ok=private_ok)
            self.assertEqual(found.error, urlguard.NO_URL)

    def test_a_scheme_that_is_not_http_is_refused(self):
        for url in ('ftp://box/v1', 'file:///etc/passwd', 'localhost:11434', 'gopher://box'):
            for private_ok in (True, False):
                with self.subTest(url=url, private_ok=private_ok), _serving(_never):
                    found = _connect(SECRET, url, private_ok=private_ok)
                self.assertFalse(found.ok)
                self.assertIn('http://', found.error)

    def test_a_url_with_no_host_is_refused(self):
        for private_ok in (True, False):
            with self.subTest(private_ok=private_ok), _serving(_never):
                found = _connect('x', 'http:///v1/models', private_ok=private_ok)
            self.assertEqual(found.error, urlguard.NO_HOST)


class ThePlanePicksTheKind(unittest.TestCase):
    def test_the_plane_picks_the_kind(self):
        self.assertEqual(kind_for(ENDPOINT, LOCAL), ENDPOINT_SERVER_LOCAL)
        self.assertEqual(kind_for(ENDPOINT, CLOUD), ENDPOINT_SERVER_CLOUD)

    def test_an_unrecognised_plane_gets_the_GUARDED_kind(self):
        # A plane nobody has named yet must not inherit permission to call a private address.
        self.assertEqual(kind_for(ENDPOINT, 'whatever-comes-next'), ENDPOINT_SERVER_CLOUD)


if __name__ == '__main__':
    unittest.main()
