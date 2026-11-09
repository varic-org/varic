"""The URL policy, and the shapes a person actually pastes.

Run from services/:
    python -m unittest credentials_core.tests.test_urlguard -v

Every case here came from a review of the first cut, and each one was a real defect rather
than a hypothetical: the guard raised instead of refusing, the probe fetched the wrong path,
the cloud plane admitted a range, or the probe and the runtime disagreed about the same
stored string. Hermetic — the resolver is patched, nothing dials.
"""

import ast
import unittest
from pathlib import Path
from unittest import mock

from .. import urlguard

# ENDPOINT is the integration id; llm_core's provider key is spelled the same word, and
# `test_registry_contract` forbids spelling either of them as a literal anywhere but the
# registry — so the name travels rather than the string.
from ..registry import ENDPOINT
from .test_endpoint_connect import _connect

_SERVICES = Path(__file__).resolve().parent.parent.parent


def _trims(path):
    """The lines in `path` that trim a trailing slash off something.

    READ AS CODE, not as text: every one of the three divergent normalisers was written with
    `.rstrip('/')`, and a grep for it also hits the docstrings explaining why they were
    wrong — a gate that fires on its own explanation is one people learn to delete.
    """
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != 'rstrip':
            continue
        if any(isinstance(a, ast.Constant) and a.value == '/' for a in node.args):
            found.append(node.lineno)
    return found


def _resolves_to(*addresses):
    """Patch the resolver to hand back exactly these addresses, getaddrinfo-shaped."""
    infos = [(2, 1, 6, '', (a, 0)) for a in addresses]
    return mock.patch.object(urlguard.socket, 'getaddrinfo', return_value=infos)


class AMalformedAddressIsRefusedNotRaised(unittest.TestCase):
    """`urlparse` raises on some of these. A guard whose contract is "return the sentence"
    may not hand its caller an exception instead — the route above would 500 on a paste."""

    def test_an_unclosed_ipv6_literal_refuses(self):
        for url in ('http://[::1', 'https://[fe80::1', 'http://[not-an-address'):
            with self.subTest(url=url):
                self.assertEqual(urlguard.refuse(url, private_ok=True), urlguard.NO_HOST)

    def test_the_same_is_true_on_the_cloud_plane(self):
        self.assertEqual(urlguard.refuse('https://[::1', private_ok=False), urlguard.NO_HOST)


class TheProbeUrlIsBuiltNotConcatenated(unittest.TestCase):
    """`base + path` looked right and silently fetched the wrong resource."""

    def test_a_fragment_does_not_swallow_the_path(self):
        # The bug: 'http://h:11434/#' + '/v1/models' dials '/', the server answers its root
        # banner, and the user is told their address points at something in front of it.
        self.assertEqual(
            urlguard.probe_url('http://h:11434/#', '/v1/models'), 'http://h:11434/v1/models'
        )

    def test_a_query_is_dropped_because_a_prefix_cannot_carry_one(self):
        self.assertEqual(
            urlguard.probe_url('http://h:11434/?x=1', '/v1/models'), 'http://h:11434/v1/models'
        )

    def test_surrounding_whitespace_and_trailing_slashes_normalise(self):
        for raw in (' http://h:11434 ', 'http://h:11434/', 'http://h:11434//'):
            with self.subTest(raw=raw):
                self.assertEqual(urlguard.probe_url(raw, '/v1/models'), 'http://h:11434/v1/models')

    def test_a_path_prefix_survives(self):
        """A gateway published under a sub-path is ordinary — LiteLLM does it by default."""
        self.assertEqual(
            urlguard.probe_url('https://gw.example/llm/', '/v1/models'),
            'https://gw.example/llm/v1/models',
        )


class OneNormaliserOrNone(unittest.TestCase):
    """THE THIRD TIME this class of bug appeared on this branch, so it is now a gate.

    One stored string had three readers with three rules — the save stored it raw, the wire
    did `.strip().rstrip('/')`, the probe rebuilt it from the parse — and each divergence
    produced the same symptom: a connection that tests green and cannot run. Whitespace was
    fixed once, the fragment once, and the rules stayed different. So `urlguard.canonical`
    is the one rule, and this fails if a second one grows back.

    The detector is the trailing-slash trim, because that is what all three copies had in
    common and what a fourth would be written with. `llm_core/providers/target.py` still
    carries one and is deliberately NOT on this list: its value is handed to `_base_url` as
    an override and canonicalised there, so it cannot produce a different wire URL — the
    behavioural test below is what actually pins that.
    """

    #: Every reader of a stored endpoint URL, except the module that owns the rule.
    GUARDED = (
        'credentials_core/serverprobe.py',
        'credentials_core/modelcaps.py',
        'llm_core/providers/base.py',
        # The CLOUD twins. Added after the fact, and that lateness is the lesson: this gate
        # was written by a pass scoped out of services/backend, so the two files that had the
        # very same defect could not be named by the very gate built to catch it — and one of
        # them (the setter) was a second normaliser at the time. A gate that stops at the
        # boundary of whoever wrote it protects the half nobody was worried about.
        'backend/devtools/api/endpoint.py',
        'backend/devtools/models/projects/project_credential.py',
        # Pi's side: the one place its models.json is built, and the model listing that
        # reads it back. Both once dialled the stored base without its `/v1`.
        'agents_core/login.py',
        'agents_core/models.py',
        # Test server's checks: every module that builds a URL for a run, and the stream
        # reader beside `bounded`. No check may grow its own trim.
        'credentials_core/bounded_sse.py',
        'credentials_core/checks/context.py',
        'credentials_core/checks/engine.py',
        'credentials_core/checks/c_connect.py',
        'credentials_core/checks/c_reply.py',
        'credentials_core/checks/c_tools.py',
        'credentials_core/checks/c_window.py',
        'credentials_core/checks/c_agent.py',
        'credentials_core/checks/c_stream.py',
        'backend/devtools/endpoint_checks.py',
    )

    def test_the_detector_finds_the_one_place_that_is_allowed_to_normalise(self):
        # The haystack check: a detector that matches nothing passes over every file.
        self.assertTrue(_trims(_SERVICES / 'credentials_core/urlguard.py'))

    def test_no_second_normaliser_of_a_stored_url(self):
        offenders = []
        for rel in self.GUARDED:
            path = _SERVICES / rel
            self.assertTrue(path.exists(), rel)
            offenders += [f'{rel}:{line}' for line in _trims(path)]
        self.assertEqual(
            offenders,
            [],
            'a stored server address normalises in exactly one place — call '
            'urlguard.canonical instead:\n' + '\n'.join(offenders),
        )

    def test_the_probe_and_the_wire_dial_the_same_host_for_the_same_paste(self):
        """The behavioural half. `_base_url` is what every real call resolves through, and
        `probe_url` is what the check dialled — for any paste, the same prefix."""
        from llm_core.providers.base import _base_url
        from llm_core.providers.target import endpoint_target

        for typed in (
            '  http://box:11434  ',
            'http://box:11434/',
            'http://box:11434//',
            'http://box:11434/#',
            'http://box:11434/?x=1',
            'https://gw.example/llm/',
            'http://box:11434/#/chat',
        ):
            with self.subTest(typed=typed):
                canonical = urlguard.canonical(typed)
                self.assertEqual(urlguard.probe_url(typed, '/v1/models'), canonical + '/v1/models')
                self.assertEqual(_base_url(ENDPOINT, typed), canonical)
                # The project-target read gets there too, via the same resolver.
                stored, _ = endpoint_target(typed)
                self.assertEqual(_base_url(ENDPOINT, stored), canonical)


class APastedSecretInTheAddressIsRefused(unittest.TestCase):
    """`https://user:token@box/v1` is a legal paste and the userinfo IS a credential. It
    would land in `endpoint_base_url`, which is plaintext in `~/.varic` — defeating the
    three-field split whose whole point is that exactly ONE field is secret."""

    def test_userinfo_is_refused_on_both_planes_before_anything_leaves_the_process(self):
        for url in (
            'http://user:token@localhost:11434',
            'https://user:token@gpu-01.acme.example',
            'http://token@localhost:11434',
            'https://:token@gpu-01.acme.example',
        ):
            for private_ok in (True, False):
                with self.subTest(url=url, private_ok=private_ok):
                    self.assertEqual(
                        urlguard.refuse(url, private_ok=private_ok), urlguard.URL_HAS_CREDENTIALS
                    )

    def test_the_refusal_names_the_field_that_is_actually_sealed_and_echoes_nothing(self):
        refusal = urlguard.refuse('http://user:s3cr3t@localhost:11434', private_ok=True)
        self.assertIn('API key field', refusal)
        self.assertNotIn('s3cr3t', refusal)

    def test_the_probe_never_dials_an_address_carrying_a_secret(self):
        def never(request):
            raise AssertionError(f'dialled {request.url}')

        with mock.patch('httpx.Client', never):
            verdict = _connect('', 'http://user:token@localhost:11434')
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.error, urlguard.URL_HAS_CREDENTIALS)

    def test_an_address_already_stored_with_userinfo_is_laundered_not_published(self):
        """What the store writes back for a connection saved before the refusal existed.

        The first row also loses its trailing `/v1`: `without_credentials` publishes the
        CANONICAL address, and the canonicaliser absorbs that segment because every dialler
        appends its own (see `ABaseUrlThatAlreadyNamesV1`). Same server, one spelling — what
        this case is about is the secret, and the secret is still gone.
        """
        for stored, written in (
            ('https://user:token@box:8443/v1', 'https://box:8443'),
            ('http://token@localhost:11434', 'http://localhost:11434'),
            ('http://user:token@[::1]:8080/llm', 'http://[::1]:8080/llm'),
            ('http://localhost:11434', 'http://localhost:11434'),
        ):
            with self.subTest(stored=stored):
                self.assertEqual(urlguard.without_credentials(stored), written)


class TheCloudPlaneRefusesEveryInternalRange(unittest.TestCase):
    def test_carrier_grade_nat_is_internal(self):
        """100.64.0.0/10 (RFC 6598) is neither `is_private` nor `is_reserved` on some
        interpreters, and on a rented box it reaches the provider's own infrastructure.
        It is also the range whose classification CPython has MOVED between versions, so
        the named-property union enforced a different policy per base image."""
        with _resolves_to('100.64.0.1'):
            self.assertEqual(
                urlguard.refuse('https://cgnat.example', private_ok=False), urlguard.CLOUD_PRIVATE
            )

    def test_a_nat64_address_never_reaches_the_metadata_endpoint(self):
        """64:ff9b::/96 is "global" to the registry; a NAT64 gateway turns 64:ff9b::a9fe:a9fe
        into 169.254.169.254."""
        with _resolves_to('64:ff9b::a9fe:a9fe'):
            self.assertEqual(
                urlguard.refuse('https://nat64.example', private_ok=False), urlguard.CLOUD_PRIVATE
            )

    def test_the_ranges_that_were_already_covered_stay_covered(self):
        for address in (
            '127.0.0.1',
            '169.254.169.254',
            '10.0.0.5',
            '192.168.1.50',
            '172.16.0.1',
            '0.0.0.0',
            '::1',
            '::ffff:169.254.169.254',
            '224.0.0.1',
            '240.0.0.1',
        ):
            with self.subTest(address=address), _resolves_to(address):
                self.assertEqual(
                    urlguard.refuse('https://x.example', private_ok=False), urlguard.CLOUD_PRIVATE
                )

    def test_one_internal_address_among_public_ones_still_refuses(self):
        """A name with several A records is refused if ANY of them is internal — the
        attacker picks which one the connection uses, not us."""
        with _resolves_to('93.184.216.34', '169.254.169.254'):
            self.assertEqual(
                urlguard.refuse('https://mixed.example', private_ok=False), urlguard.CLOUD_PRIVATE
            )

    def test_a_genuinely_public_address_passes(self):
        with _resolves_to('93.184.216.34'):
            self.assertIsNone(urlguard.refuse('https://ok.example', private_ok=False))

    def test_the_local_plane_never_asks_the_resolver(self):
        """An offline laptop still runs its own server; a DNS round trip would fail it."""
        with mock.patch.object(urlguard.socket, 'getaddrinfo', side_effect=AssertionError):
            self.assertIsNone(urlguard.refuse('http://localhost:11434', private_ok=True))


class ValidateReturnsAVerdictForEveryPaste(unittest.TestCase):
    """`httpx.InvalidURL` is NOT an `httpx.HTTPError` — its mro is (InvalidURL, Exception) —
    so catching the latter alone let a bad paste escape as a traceback.

    Building the probe URL from the parsed pieces closed most of that hole on its own:
    `urlparse` strips tabs and newlines (the WHATWG rule browsers follow), so a wrapped
    paste is normalised rather than handed to httpx raw — pinned below WITHOUT a network
    call, since asserting on the dial would depend on what happens to be listening. What
    reaches httpx malformed is a host only IT rejects, which is what the catch is for."""

    def test_a_wrapped_or_tabbed_paste_is_normalised_before_it_is_dialled(self):
        for raw, dialled in (
            ('http://local\thost:11434', 'http://localhost:11434/v1/models'),
            ('http://localhost:11434\r\n', 'http://localhost:11434/v1/models'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(urlguard.probe_url(raw, '/v1/models'), dialled)

    def test_a_host_only_httpx_rejects_is_a_verdict_not_a_traceback(self):
        """An octal IPv4 literal. httpx refuses to dial it, before any socket opens."""
        verdict = _connect('', 'http://0177.0.0.1')
        self.assertFalse(verdict.ok)
        self.assertIn('InvalidURL', verdict.error)

    def test_an_unclosed_bracket_is_a_verdict_on_both_planes(self):
        for private_ok in (True, False):
            with self.subTest(private_ok=private_ok):
                verdict = _connect('', 'http://[::1', private_ok=private_ok)
                self.assertFalse(verdict.ok)
                self.assertEqual(verdict.error, urlguard.NO_HOST)


class ABaseUrlThatAlreadyNamesV1(unittest.TestCase):
    """`https://host/v1` is the form every OpenAI-compatible client asks for — the openai
    SDK's `base_url`, every curl example, and what a person copies off their own server's
    README. Everything here appends its own `/v1/...` (`serverprobe.MODELS_PATH`,
    `wire_chat.CHAT_PATH`, `wire_messages`), so a base that already ends in `/v1` was dialled
    as `/v1/v1/models` and came back 404 — and the sentence blamed the ADDRESS, telling the
    person their server "does not list what it serves" when it does. Found connecting a real
    hosted Qwen 3.6 35B through the Models page (2026-09-24).

    The canonicaliser absorbs ONE trailing `/v1`, so both spellings name the same server. A
    path prefix in front of it survives — a gateway at `/anthropic/v1` is a real shape this
    repo already meets (`serverprobe`'s own note about `/anthropic/v1/models`).
    """

    def test_both_spellings_of_the_same_server_are_one_address(self):
        self.assertEqual(
            urlguard.canonical('https://model1.varic.ai/v1'),
            urlguard.canonical('https://model1.varic.ai'),
        )

    def test_the_probe_asks_for_v1_models_once(self):
        self.assertEqual(
            urlguard.probe_url('https://model1.varic.ai/v1', '/v1/models'),
            'https://model1.varic.ai/v1/models',
        )

    def test_a_trailing_slash_after_v1_is_the_same_address(self):
        self.assertEqual(
            urlguard.canonical('https://model1.varic.ai/v1/'), 'https://model1.varic.ai'
        )

    def test_a_gateway_prefix_in_front_of_v1_survives(self):
        self.assertEqual(
            urlguard.probe_url('https://gw.acme.com/anthropic/v1', '/v1/models'),
            'https://gw.acme.com/anthropic/v1/models',
        )

    def test_a_segment_that_merely_starts_with_v1_is_left_alone(self):
        self.assertEqual(
            urlguard.canonical('https://gw.acme.com/v1beta'), 'https://gw.acme.com/v1beta'
        )

    def test_a_server_at_the_root_is_unchanged(self):
        self.assertEqual(urlguard.canonical('http://box:11434'), 'http://box:11434')


class AnOpenAiClientIsHandedTheV1Base(unittest.TestCase):
    """The openai SDK (and pi, which builds one) appends `/chat/completions` to its base and
    nothing else, so the base it is handed must carry the `/v1` that `canonical` absorbed.
    Without it pi dialled `host/chat/completions`: a 404 on Ollama, vLLM and LM Studio."""

    def test_both_spellings_give_the_v1_base(self):
        for typed in ('http://box:11434', 'http://box:11434/v1', ' http://box:11434/v1/ '):
            with self.subTest(typed=typed):
                self.assertEqual(urlguard.openai_base(typed), 'http://box:11434/v1')

    def test_it_dials_what_the_probe_dials(self):
        for typed in ('http://box:11434/v1', 'https://gw.acme.com/llm/', 'https://g/v1beta/openai'):
            with self.subTest(typed=typed):
                self.assertEqual(
                    urlguard.openai_base(typed) + '/models', urlguard.probe_url(typed, '/v1/models')
                )

    def test_it_is_idempotent(self):
        once = urlguard.openai_base('http://box:11434')
        self.assertEqual(urlguard.openai_base(once), once)


if __name__ == '__main__':
    unittest.main()
