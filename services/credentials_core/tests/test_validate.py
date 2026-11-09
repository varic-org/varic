"""The vendor's verdict on a secret, asked the same way from both planes.

Run from services/:
    python -m unittest credentials_core.tests.test_validate -v

`validate.py` was moved out of the cloud backend and rewritten from `requests` onto `httpx`
so the local orchestrator could run the same check. Every CALLER's suite patches it out — the
endpoint tests want to prove what a save does with a verdict, not what GitHub says — so the
rewrite itself arrived with no test of its own, and both halves of the rewrite are invisible
to a caller: `follow_redirects=True` (httpx does NOT follow by default where requests did, so
a RENAMED repo answering 301 would stamp a working token as broken) and the scope check.

Hermetic. `httpx.get` is replaced with a shim that drives REAL httpx through a
`MockTransport`, not with a stub that records keywords: the redirect case has to be answered
by httpx's own redirect machinery, or the test would assert that a keyword is spelled rather
than that a renamed repo still validates — and a keyword assertion survives the day someone
swaps the client for one that spells it differently.
"""

import json
import unittest
from unittest.mock import Mock, patch

import httpx

from ..provenance import GRANT_EXPIRED, TOKEN_SCOPES, VALIDATED_AT, VALIDATION_ERROR
from ..registry import ANTHROPIC_API_KEY, ANTHROPIC_SUBSCRIPTION, GITHUB_PAT
from ..validate import (
    _CHECKER,  # the dispatch table itself, patched to prove the final scrub
    MALFORMED_SECRET,
    NO_SECRET,
    REDACTED,
    Verdict,
    stamps,
    validate,
)

GH_SECRET = 'ghp_the_user_typed_this'
NOW = '2026-09-08T00:00:00Z'


def _serving(handler):
    """Patch `httpx.get` with one backed by `handler`, honouring `follow_redirects`."""

    def get(url, *, headers=None, timeout=None, follow_redirects=False):
        transport = httpx.MockTransport(handler)
        with httpx.Client(transport=transport, follow_redirects=follow_redirects) as client:
            return client.get(url, headers=headers, timeout=timeout)

    return patch('httpx.get', get)


def _github(user=None, repo=None, seen=None):
    """A handler answering `/user` and `/repos/...`, recording every path it is asked for."""

    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        if request.url.path == '/user':
            return user(request) if callable(user) else user
        return repo(request) if callable(repo) else repo

    return handler


def _user(scopes, status=200):
    headers = {} if scopes is None else {'X-OAuth-Scopes': scopes}
    return httpx.Response(status, json={'login': 'someone'}, headers=headers)


def _repo(push=True, status=200):
    return httpx.Response(status, json={'permissions': {'push': push}})


def _transport_error_quoting(secret):
    """A handler that fails the way libraries actually fail: by naming the request."""

    def handler(request):
        raise httpx.ConnectError(f"proxy refused b'Authorization: Bearer {secret}'")

    return handler


class AClassicPatIsJudgedOnItsScopes(unittest.TestCase):
    def test_a_token_carrying_repo_passes_and_reports_what_it_has(self):
        with _serving(_github(user=_user('repo, workflow'))):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertEqual(verdict, Verdict(True, ('repo', 'workflow'), ''))

    def test_a_token_missing_repo_fails_and_still_reports_what_it_has(self):
        """The scopes travel with the refusal: the UI tells the user which box to tick, and
        a verdict that dropped them would leave "it does not work" as the whole answer."""
        with _serving(_github(user=_user('gist, read:org'))):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertFalse(verdict.ok)
        self.assertEqual(verdict.scopes, ('gist', 'read:org'))
        self.assertIn('repo', verdict.error)

    def test_a_scoped_token_is_never_asked_about_the_repo(self):
        """A classic PAT is settled by the header. A second call would make the verdict
        depend on a repo the project may not even have named yet."""
        seen = []
        with _serving(_github(user=_user('repo'), seen=seen)):
            validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertEqual(seen, ['https://api.github.com/user'])

    def test_a_401_is_an_EXPIRED_GRANT_and_stops(self):
        """401 means the credential does not authenticate AT ALL — revoked, or past its
        expiry. That is the grant ending, and its remedy is to sign in again with the same
        account rather than to paste a different secret. It used to read as a plain rejection,
        which offered the wrong fix."""
        seen = []
        with _serving(_github(user=_user(None, status=401), seen=seen)):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.expired, 'a 401 did not report the grant as ended')
        self.assertIn('grant expired', verdict.error)
        self.assertEqual(len(seen), 1, 'it asked GitHub a second time after a dead credential')

    def test_a_NON_401_rejection_is_still_a_plain_refusal(self):
        """403 alone is not an expired grant, and widening the branch would offer "sign in
        again" to somebody whose sign-in is fine: a 403 is a token that authenticates and is
        not allowed to do this — SSO not authorised, rate limit, a suspended org."""
        for status in (403, 404, 500):
            with _serving(_github(user=_user(None, status=status))):
                verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
            self.assertFalse(verdict.ok)
            self.assertFalse(verdict.expired, f'HTTP {status} was reported as an expired grant')
            self.assertIn(str(status), verdict.error)

    def test_an_unreachable_github_is_a_verdict_and_not_an_exception(self):
        def boom(request):
            raise httpx.ConnectError('name resolution failed')

        with _serving(_github(user=boom)):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertFalse(verdict.ok)
        self.assertIn('Could not reach GitHub', verdict.error)


class AFineGrainedPatFallsThroughToTheRepo(unittest.TestCase):
    """An empty `X-OAuth-Scopes` is not "no permissions" — it is a token whose permissions
    are not expressible as scopes, so the only honest check is whether it can push."""

    def test_push_permitted_passes(self):
        with _serving(_github(user=_user(''), repo=_repo(push=True))):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertEqual(verdict, Verdict(True, (), ''))

    def test_push_denied_fails_and_names_the_repo(self):
        with _serving(_github(user=_user(''), repo=_repo(push=False))):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertFalse(verdict.ok)
        self.assertIn('acme/app', verdict.error)

    def test_a_repo_the_token_cannot_see_fails_on_the_status(self):
        with _serving(_github(user=_user(''), repo=_repo(status=404))):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertFalse(verdict.ok)
        self.assertIn('404', verdict.error)

    def test_with_no_repo_named_it_asks_for_one_rather_than_guessing(self):
        seen = []
        with _serving(_github(user=_user(''), seen=seen)):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='')
        self.assertFalse(verdict.ok)
        self.assertIn('owner/name', verdict.error)
        self.assertEqual(seen, ['https://api.github.com/user'], 'nothing to probe')

    def test_a_renamed_repo_answering_301_is_followed(self):
        """THE `follow_redirects=True` GUARD. GitHub answers 301 for a repo that has been
        renamed or moved; `requests` followed that for free and `httpx` does not. Without the
        keyword this verdict is "HTTP 301", which reads to the user as a broken token and to
        the claim gate as a credential to refuse — for a token that works perfectly.
        """
        seen = []

        def repo(request):
            if request.url.path == '/repos/acme/old-name':
                return httpx.Response(301, headers={'Location': '/repos/acme/new-name'})
            return _repo(push=True)

        with _serving(_github(user=_user(''), repo=repo, seen=seen)):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/old-name')
        self.assertTrue(verdict.ok, verdict.error)
        self.assertIn('https://api.github.com/repos/acme/new-name', seen)


class TheAnthropicKeyIsCheckedThroughTheSharedClient(unittest.TestCase):
    """Constructed through `llm_core`'s `vendor_http`, so patching there is also the
    assertion that this module did not build its own thirteenth inline client."""

    def _patched(self, **kwargs):
        return patch('llm_core.providers.vendor_http.anthropic_client', **kwargs)

    def test_a_working_key_passes_with_no_scopes_at_all(self):
        client = Mock()
        with self._patched(return_value=client):
            verdict = validate(ANTHROPIC_API_KEY, 'sk-ant-works')
        self.assertEqual(verdict, Verdict(True, None, ''))
        client.models.list.assert_called_once_with(limit=1)

    def test_a_rejected_key_is_reported_as_an_authentication_failure(self):
        import anthropic

        request = httpx.Request('GET', 'https://api.anthropic.com/v1/models')
        error = anthropic.AuthenticationError(
            'nope', response=httpx.Response(401, request=request), body=None
        )
        with self._patched(side_effect=error):
            verdict = validate(ANTHROPIC_API_KEY, 'sk-ant-stale')
        self.assertEqual(verdict, Verdict(False, None, verdict.error))
        self.assertIn('authentication', verdict.error.lower())

    def test_any_other_vendor_failure_is_a_verdict_and_not_a_500(self):
        """A timeout on the request path a human is waiting behind must come back as "could
        not validate", not as an exception escaping into the endpoint.

        The verdict names the exception's CLASS and not its message. The message is written by
        whichever library raised — the SDK, httpx under it — and this string is published in
        plaintext, so the class is the most that can be said without auditing every library's
        idea of a good error text on every upgrade.
        """
        with self._patched(side_effect=RuntimeError('connection reset')):
            verdict = validate(ANTHROPIC_API_KEY, 'sk-ant-works')
        self.assertFalse(verdict.ok)
        self.assertIn('Could not validate Anthropic key', verdict.error)
        self.assertIn('RuntimeError', verdict.error)
        self.assertNotIn('connection reset', verdict.error)
        self.assertFalse(verdict.unreached)  # something answered, or we cannot say

    def test_a_request_that_never_reached_anthropic_says_so_and_is_not_a_refusal(self):
        """No route, no DNS, a timeout: nothing was said about the key. The verdict still
        fails -- it did not pass -- but carries `unreached`, so a writer can leave the record
        not checked instead of stamping a rejection the vendor never made."""
        import anthropic
        import httpx

        from credentials_core import VALIDATED_AT, VALIDATION_ERROR, record_state, unasked

        request = httpx.Request('GET', 'https://api.anthropic.com/v1/models')
        for error in (
            anthropic.APIConnectionError(request=request),
            anthropic.APITimeoutError(request=request),
        ):
            with self._patched(side_effect=error):
                verdict = validate(ANTHROPIC_API_KEY, 'sk-ant-works')
            self.assertEqual((verdict.ok, verdict.unreached), (False, True))
            self.assertIn(type(error).__name__, verdict.error)
        stale = {VALIDATED_AT: None, VALIDATION_ERROR: 'old refusal', 'label': 'kept'}
        self.assertEqual(unasked(stale), {'label': 'kept'})
        self.assertEqual(record_state(unasked(stale)), 'unchecked')

    def test_a_refused_key_is_never_unreached(self):
        import anthropic
        import httpx

        request = httpx.Request('GET', 'https://api.anthropic.com/v1/models')
        for status, cls in ((401, anthropic.AuthenticationError), (403, anthropic.PermissionDeniedError)):  # fmt: skip
            error = cls('nope', response=httpx.Response(status, request=request), body=None)
            with self._patched(side_effect=error):
                verdict = validate(ANTHROPIC_API_KEY, 'sk-ant-stale')
            self.assertEqual((verdict.ok, verdict.unreached), (False, False))


class WhatIsAnsweredBeforeAnyVendorIsAsked(unittest.TestCase):
    def test_a_kind_with_no_vendor_check_answers_none_and_not_a_failure(self):
        """None and a failing Verdict are different answers. A subscription is checked by
        driving the CLI, so "no check from here" must not stamp `validated_at: None`, which
        the claim gate reads back as a carried-over failure and refuses runs on."""
        self.assertIsNone(validate(ANTHROPIC_SUBSCRIPTION, 'anything'))
        self.assertIsNone(validate('a_kind_nobody_registered', 'anything'))

    def test_a_blank_secret_fails_without_touching_the_network(self):
        def never(request):
            raise AssertionError('a blank secret must not reach the vendor')

        with _serving(_github(user=never)):
            for secret in ('', '   ', None):
                self.assertEqual(
                    validate(GITHUB_PAT, secret), Verdict(False, None, NO_SECRET), secret
                )

    def test_a_secret_that_cannot_go_in_a_header_is_refused_before_the_network(self):
        """Whitespace and line breaks are a paste accident, and httpx reports them by quoting
        the header — the secret with it. Refused here, so nothing has to be quoted.

        Refused rather than trimmed: a stored token with a trailing newline fails at `git
        push` too, so "fine, I trimmed it" would pass a credential that does not work.
        """

        def never(request):
            raise AssertionError('an unusable secret must not reach the vendor')

        broken = {
            'trailing newline': f'{GH_SECRET}\n',
            'leading space': f'  {GH_SECRET}',
            'embedded CRLF': f'{GH_SECRET}\r\nX-Injected: 1',
            'embedded tab': f'ghp_{chr(9)}x',
        }
        with _serving(_github(user=never)):
            for label, secret in broken.items():
                with self.subTest(label):
                    verdict = validate(GITHUB_PAT, secret, github_repo='acme/app')
                    self.assertEqual(verdict, Verdict(False, None, MALFORMED_SECRET))

    def test_an_ordinary_token_is_not_caught_by_that_refusal(self):
        """The guard must cost a legitimate token nothing: real PATs and API keys are
        printable ASCII with nothing around them."""
        for secret in (GH_SECRET, 'ghp_' + 'A1b2' * 9, 'github_pat_11ABC_xyz.-_'):
            with self.subTest(secret[:12]), _serving(_github(user=_user('repo'))):
                self.assertTrue(validate(GITHUB_PAT, secret, github_repo='acme/app').ok)


class TheStampsOneValidationWrites(unittest.TestCase):
    def test_a_pass_stamps_the_time_clears_the_error_and_records_scopes(self):
        self.assertEqual(
            stamps(Verdict(True, ('repo',), ''), NOW),
            {
                VALIDATED_AT: NOW,
                VALIDATION_ERROR: '',
                TOKEN_SCOPES: ['repo'],
                GRANT_EXPIRED: False,
            },
        )

    def test_grant_expired_is_ALWAYS_written_never_merely_added(self):
        """`public_config` survives a save (the reserved-key merge), so a key that were only
        ever added would leave a row stamped expired forever once it had been expired once:
        the user reconnects, the vendor says yes, and the screen goes on telling them to sign
        in again."""
        self.assertIs(stamps(Verdict(False, (), 'HTTP 403'), NOW)[GRANT_EXPIRED], False)
        self.assertIs(stamps(Verdict(False, (), 'gone', expired=True), NOW)[GRANT_EXPIRED], True)
        self.assertIs(stamps(Verdict(True, ('repo',), ''), NOW)[GRANT_EXPIRED], False)

    def test_a_failure_clears_the_time_rather_than_leaving_a_stale_pass(self):
        out = stamps(Verdict(False, (), 'HTTP 401'), NOW)
        self.assertIsNone(out[VALIDATED_AT])
        self.assertEqual(out[VALIDATION_ERROR], 'HTTP 401')

    def test_a_kind_with_no_scope_concept_writes_no_scope_key(self):
        """`None` is not `()`. Writing `token_scopes: []` for Anthropic would tell the UI the
        key reports no scopes, which is the fine-grained-PAT signal, not the truth here."""
        self.assertNotIn(TOKEN_SCOPES, stamps(Verdict(True, None, ''), NOW))


class ASecretNeverSurvivesIntoPublicConfig(unittest.TestCase):
    """`stamps()` writes into `public_config`, which is plaintext JSON on the user's disk by
    its own DDL comment and is served to the browser. A verdict's `error` is the one field
    built from a string the vendor layer chose, so it is the one that can leak the secret.
    """

    def _leaks(self, verdict):
        return GH_SECRET in json.dumps(stamps(verdict, NOW))

    def test_no_ordinary_refusal_echoes_the_secret(self):
        cases = {
            'rejected': (_github(user=_user(None, status=401)), 'acme/app'),
            'missing scope': (_github(user=_user('gist')), 'acme/app'),
            'no push': (_github(user=_user(''), repo=_repo(push=False)), 'acme/app'),
            'unreachable repo': (_github(user=_user(''), repo=_repo(status=404)), 'acme/app'),
            'no repo named': (_github(user=_user('')), ''),
        }
        for label, (handler, repo) in cases.items():
            with self.subTest(label), _serving(handler):
                verdict = validate(GITHUB_PAT, GH_SECRET, github_repo=repo)
                self.assertFalse(verdict.ok)
                self.assertFalse(self._leaks(verdict), verdict.error)

    def test_a_transport_error_naming_the_secret_does_not_reach_public_config(self):
        """WAS A KNOWN DEFECT, fixed 2026-09-08. Kept as the regression pin.

        A secret containing CR/LF cannot go in a header, and httpx says so by raising
        `LocalProtocolError` whose message QUOTES THE HEADER — the secret with it. That is an
        `httpx.HTTPError`, so `_github_pat` caught it and interpolated the exception verbatim
        into `Verdict.error`, which `stamps()` writes to `public_config`: the plaintext field
        the browser reads back. The user pasted a broken token and got it published.

        The message below is the real one, observed from httpx 0.27 against this module at the
        defective HEAD (`Could not reach GitHub: Illegal header value b'Bearer <secret>'`); it
        is raised from a stub rather than by a real send so the test needs no network. Today
        the stub is never called — `_unusable` refuses this secret first — and the assertion
        that it is never called is half of what this pins. The other half, that a transport
        exception is never interpolated at all, is the sibling test below.
        """
        secret = f'{GH_SECRET}\r\nX-Injected: 1'

        def raiser(*args, **kwargs):
            raise httpx.LocalProtocolError(f"Illegal header value b'Bearer {secret}'")

        with patch('httpx.get', raiser):
            verdict = validate(GITHUB_PAT, secret, github_repo='acme/app')
        self.assertFalse(verdict.ok)
        self.assertFalse(self._leaks(verdict), verdict.error)

    def test_a_transport_error_on_a_WELL_FORMED_secret_is_named_by_class_only(self):
        """The general property, independent of what the secret looks like: no exception TEXT
        reaches the verdict. Libraries put the request in their error messages — a proxy
        failure, a redirect, a protocol error — and none of that is auditable on every
        upgrade, so a published field gets the exception's class and nothing else.
        """
        for where, handler in (
            ('/user', _github(user=_transport_error_quoting(GH_SECRET))),
            ('/repos', _github(user=_user(''), repo=_transport_error_quoting(GH_SECRET))),
        ):
            with self.subTest(where), _serving(handler):
                verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
            self.assertFalse(verdict.ok)
            self.assertFalse(self._leaks(verdict), verdict.error)
            self.assertEqual(verdict.error, 'Could not reach GitHub (ConnectError).')
            # Nothing was said about the token: a writer leaves the record not checked.
            self.assertTrue(verdict.unreached)

    def test_the_scrub_catches_a_message_no_reviewer_did(self):
        """The belt to the braces. Every message above is a fixed sentence, but the field is
        plaintext and published, so the LAST thing `validate` does is refuse to hand back an
        error containing the secret — whatever a future checker decides to interpolate.
        """

        def leaky(secret, github_repo):
            return Verdict(False, (), f'Vendor said: Bearer {secret} is bad')

        with patch.dict(_CHECKER, {GITHUB_PAT: leaky}):
            verdict = validate(GITHUB_PAT, GH_SECRET, github_repo='acme/app')
        self.assertEqual(verdict, Verdict(False, (), REDACTED))
        self.assertFalse(self._leaks(verdict))


if __name__ == '__main__':
    unittest.main()
