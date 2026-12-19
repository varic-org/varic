"""Ask the VENDOR whether a secret still works — one answer, both planes.

`provenance.py` next door already owns the KEY NAMES a validation writes
(`validated_at` / `validation_error` / `token_scopes`) and states why they live beside the
secret rather than in a second table. This module owns the other half: what actually
produces those values. Both were on cloud only, in `devtools/api/core_credentials.py`, which
the local orchestrator cannot import at all — Django. So the local plane had no vendor check
for a GitHub token, and the stamps a shared reader consults were written by one plane and
read by two. That is the two-store defect in the validation layer, which is the same shape
this package exists to delete for the secrets themselves.

WHY THIS IS ALLOWED TO TOUCH THE NETWORK when the rest of the package is pure. The purity
gate forbids a HOST — django, fastapi, ninja, the orchestrator — because a store is an
argument, not an import, and a host import makes `resolve()` untestable without a database.
A vendor is not a host: `api.github.com` is the same address from both planes, and there is
nothing to inject that would make the answer differ. Both imports are deferred into the
functions anyway, so `import credentials_core` costs no new dependency in a context (the
runner) that never validates anything.

`httpx` and not `requests`, because the orchestrator ships httpx and no requests at all,
while the backend ships both. One client, chosen by which one exists on both planes.
`follow_redirects=True` restores the behaviour the cloud path had for free under requests: a
RENAMED repo answers 301, and without it a valid fine-grained token reads as no access.

WHAT A FAILURE IS ALLOWED TO SAY. `Verdict.error` is written by `stamps()` into
`public_config`, which is plaintext on disk and served to the browser, so it is composed from
a FIXED VOCABULARY plus non-secret facts — a status code, the repo the project named, an
exception's class. Never from an exception's message: httpx reports a header it cannot send by
quoting it, so `Bearer <secret>` used to land in that published field for anyone who pasted a
token with a newline in it. `_unusable` refuses such a secret before the vendor call and
`_scrubbed` is the belt-and-braces check on the way out.

YOUR SERVER IS NOT CHECKED HERE. The `endpoint` kinds are judged by Test server
(`checks`), which owns the conversation with a host varic does not own; this file is for
credentials a fixed vendor answers for.

The dispatch is a TABLE keyed by kind, the same shape `registry._KIND_BY_PLANE` and the local
provider's `_SOURCE` use. `None` for a kind is a DECLARED ABSENT CAPABILITY, never a stub
that raises: a Claude SUBSCRIPTION is checked by driving the bundled CLI
(`orchestrator/credential_probe.py`), which is a model call and not an HTTP auth probe, so
asking here returns "no vendor check from here" and the caller says so.
"""

from typing import NamedTuple

from .provenance import GRANT_EXPIRED, TOKEN_SCOPES, VALIDATED_AT, VALIDATION_ERROR
from .registry import (
    ANTHROPIC_API_KEY,
    GITHUB_PAT,
    kind_for,
)

#: Bounded because every caller runs this on a request path a human is waiting behind. The
#: Anthropic SDK's own default is 600s, which is not a timeout, it is a hang.
TIMEOUT_S = 10

_GITHUB_USER = 'https://api.github.com/user'
_GITHUB_REPO = 'https://api.github.com/repos/{repo}'
_GITHUB_HEADERS = {'Accept': 'application/vnd.github+json'}

#: The scope a classic PAT must carry to push a branch and open a PR.
_REQUIRED_SCOPE = 'repo'

NO_SECRET = 'No secret is stored for this credential.'

#: A secret that cannot go in an `Authorization` header as typed. Almost always a paste that
#: caught a newline or the spaces around the token, so the message says how to fix it.
MALFORMED_SECRET = (
    'That does not look like a token: it has surrounding whitespace or a line break in it. '
    'Copy it again with nothing around it.'
)

#: What the scrub below emits when it catches a message it must not publish.
REDACTED = 'The vendor check failed. The reason is withheld because it quoted the secret.'

#: The scrub only fires for a secret long enough to BE one. A one-character "secret" is
#: contained in almost every English sentence, and scrubbing on it would replace honest
#: refusals that leak nothing with `REDACTED`.
_SCRUB_MIN = 8


class Verdict(NamedTuple):
    """One vendor answer.

    `scopes` is `None` — not `[]` — for a credential that HAS no scope concept, so a caller
    stamps `token_scopes` because the validator produced scopes rather than because it
    remembered that GitHub is the one with scopes. An empty tuple is a real answer: a
    fine-grained PAT reports no scopes at all, which is why the repo probe exists.
    """

    ok: bool
    scopes: tuple | None
    error: str
    #: THE GRANT IS GONE, as opposed to the secret being wrong. Two failures with two
    #: different remedies: a rejected credential wants a different secret, an ended grant
    #: wants the same account signed in again. It is a field rather than a phrase inside
    #: `error` because a screen can only offer a button for a distinction it can SEE, and
    #: parsing the sentence back out would put the classifier in the reader — the defect
    #: `state.py` exists to delete.
    #:
    #: Defaults False, so every existing `Verdict(...)` construction means exactly what it
    #: meant before: a failure that is a refusal until a checker says otherwise.
    expired: bool = False
    #: THE VENDOR WAS NEVER ASKED: the request did not reach it, so there is no answer to
    #: record. A field for the reason `expired` gives -- a writer cannot tell "refused" from
    #: "could not ask" out of a sentence -- and it is the writer that acts on it: `stamps()`
    #: is unchanged and still describes a failure, so a caller that does not look records
    #: what it always did. The Anthropic key check and the GitHub token check set it, for a
    #: transport failure.
    unreached: bool = False
    #: GitHub knows the token, and the token may not push to the repo it was asked about. Any
    #: other failure there (a rate limit, GitHub's own error) says nothing of its access.
    denied: bool = False


def validate(kind, secret, *, github_repo=''):
    """The vendor's verdict on `secret`, or None when this kind has no vendor check here.

    None and a failing `Verdict` are different answers and callers must not conflate them: a
    kind nobody can check is not a credential that failed, and stamping `validated_at: None`
    for it would record a failure that never happened — which `_validation_state` reads back
    as "carried-over failure", refusing runs for a credential the vendor never rejected.
    """
    checker = _CHECKER.get(kind)
    if checker is None:
        return None
    secret = secret or ''
    if not secret.strip():
        return Verdict(False, None, NO_SECRET)
    if _unusable(secret):
        return Verdict(False, None, MALFORMED_SECRET)
    return _scrubbed(checker(secret, github_repo), secret)


def stamps(verdict, now):
    """The `public_config` keys ONE validation writes, given `now` as an ISO string.

    Shared with the same argument `PUBLIC_CONFIG_KEYS` is shared with: a stamp written under
    a key the reader does not check is a credential that silently reads as never-validated,
    and two planes composing this dict by hand is exactly how one of them ends up doing that.
    """
    out = {
        VALIDATED_AT: now if verdict.ok else None,
        VALIDATION_ERROR: '' if verdict.ok else verdict.error,
        # ALWAYS WRITTEN, never merely set when true. `public_config` survives a save (the
        # reserved-key merge), so a key that is only ever added would leave a row stamped
        # expired forever once it had been expired once — the user reconnects, the vendor
        # says yes, and the screen goes on telling them to sign in again.
        GRANT_EXPIRED: bool(verdict.expired),
    }
    if verdict.scopes is not None:
        out[TOKEN_SCOPES] = list(verdict.scopes)
    return out


def _unusable(secret):
    """True for a secret no vendor call can even attempt: it would not fit in a header.

    Answered HERE rather than by letting httpx raise, because httpx reports it by quoting the
    offending header — the secret with it — and this function's caller publishes what it
    returns. Rejecting rather than stripping is the honest answer: a stored token with a
    trailing newline fails at `git push` too, so a verdict of "fine, I trimmed it" would pass
    a credential that does not work. Legitimate tokens are printable ASCII with nothing
    around them, so nothing real is rejected here.
    """
    return secret != secret.strip() or any(ord(c) < 32 or ord(c) == 127 for c in secret)


def _scrubbed(verdict, secret):
    """Last line of defence: never publish an error containing the secret.

    The real guarantee is upstream — every message below is a fixed sentence plus non-secret
    facts (a status code, a repo name, an exception CLASS). This exists because `Verdict.error`
    is written by `stamps()` into plaintext `public_config` that the browser reads back, so the
    day someone interpolates one more vendor string the failure should be a useless message,
    not a disclosed credential.
    """
    if len(secret) >= _SCRUB_MIN and secret in verdict.error:
        return verdict._replace(error=REDACTED)
    return verdict


def _unreachable(exc):
    """A transport failure named by its CLASS, never by its message.

    httpx puts the offending request in the text of several of these — `LocalProtocolError`
    quotes the whole header line — and that text is published. A class name is fixed
    vocabulary: it tells support what broke and can embed nothing the user typed.
    """
    return f'{_UNREACHED}{type(exc).__name__}).'


#: How every `_unreachable` sentence starts. Fixed vocabulary, so `not_reached` can read it.
_UNREACHED = 'Could not reach GitHub ('


def not_reached(public_config) -> bool:
    """Whether the failure recorded on a row is `_unreachable`'s: the check never got an
    answer, so nothing was said about the credential. No writer stores that any more (they
    act on `Verdict.unreached`); this is for the rows stamped before they did, which still
    classify as `invalid` and which a surface must not call "rejected". Beside the writer
    of the sentence, so the reader of it cannot drift from it."""
    return ((public_config or {}).get(VALIDATION_ERROR) or '').startswith(_UNREACHED)


def _github_pat(secret, github_repo):
    """Classic PAT: read `X-OAuth-Scopes`. A fine-grained PAT reports none, so fall through
    to proving push access on the repo the project actually names."""
    import httpx

    try:
        resp = httpx.get(
            _GITHUB_USER,
            headers={'Authorization': f'Bearer {secret}', **_GITHUB_HEADERS},
            timeout=TIMEOUT_S,
            follow_redirects=True,
        )
    except httpx.HTTPError as exc:
        return Verdict(False, (), _unreachable(exc), unreached=True)
    if resp.status_code == 401:
        # THE ONE REAL WRITER of `expired`, and it is a real vendor answer rather than a
        # guess. 401 from `GET /user` means the credential does not authenticate AT ALL —
        # revoked, or past its expiry date. That is the grant ending, and its remedy is to
        # sign in again with the same account.
        #
        # 401 ALONE. A 403 is a token that authenticates and is not allowed to do this (SSO
        # not authorised, rate limit, a suspended org) and a 404 is a token that cannot see
        # the resource; both are refusals whose remedy is different again, so widening this
        # branch would offer "sign in again" to someone whose sign-in is perfectly fine.
        return Verdict(
            False,
            (),
            'GitHub no longer accepts this credential — the grant expired or was revoked.',
            expired=True,
        )
    if resp.status_code != 200:
        return Verdict(False, (), f'GitHub rejected the token (HTTP {resp.status_code}).')
    header = resp.headers.get('X-OAuth-Scopes', '')
    scopes = tuple(s.strip() for s in header.split(',') if s.strip())
    if scopes:
        if _REQUIRED_SCOPE not in scopes:
            return Verdict(False, scopes, "GitHub token is missing the required 'repo' scope.")
        return Verdict(True, scopes, '')
    return _github_repo_access(secret, github_repo, scopes)


def _github_repo_access(secret, github_repo, scopes):
    """The fine-grained path: validate by actual push access to the named repo."""
    import httpx

    if not github_repo or '/' not in github_repo:
        return Verdict(
            False,
            scopes,
            'Token reports no scopes (fine-grained?). Set the repo (owner/name) '
            'so access can be verified.',
        )
    try:
        resp = httpx.get(
            _GITHUB_REPO.format(repo=github_repo),
            headers={'Authorization': f'Bearer {secret}', **_GITHUB_HEADERS},
            timeout=TIMEOUT_S,
            follow_redirects=True,
        )
    except httpx.HTTPError as exc:
        return Verdict(False, scopes, _unreachable(exc), unreached=True)
    if resp.status_code != 200:
        return Verdict(
            False,
            scopes,
            f'Token cannot access {github_repo} (HTTP {resp.status_code}).',
            denied=resp.status_code == 404,
        )
    permissions = (resp.json() or {}).get('permissions', {})
    if not permissions.get('push'):
        return Verdict(False, scopes, f'Token lacks push access to {github_repo}.', denied=True)
    return Verdict(True, scopes, '')


def _anthropic_api_key(secret, github_repo):
    """Zero-token, unbilled auth check: `GET /v1/models` through the SDK.

    Constructed through `llm_core.vendor_http`, never inline: that module exists because the
    cloud backend was building `anthropic.Anthropic(...)` in twelve places, and a thirteenth
    here would be the first one the desktop plane also runs. Imported lazily so this package
    still imports on a plane that ships neither the SDK nor llm_core.
    """
    import anthropic

    from llm_core import vendor_http

    try:
        vendor_http.anthropic_client(secret, timeout=TIMEOUT_S).models.list(limit=1)
        return Verdict(True, None, '')
    except anthropic.AuthenticationError:
        return Verdict(False, None, 'Anthropic rejected the API key (authentication failed).')
    except Exception as exc:
        return Verdict(
            False,
            None,
            f'Could not validate Anthropic key ({type(exc).__name__}).',
            # No route, no DNS, a timeout: nothing was said about the key.
            unreached=isinstance(exc, anthropic.APIConnectionError),
        )


def unasked(public_config) -> dict:
    """`public_config` for a check that never reached the vendor (`Verdict.unreached`): what
    an earlier check said is dropped and nothing is put in its place, so the record reads
    as not checked (`state.record_state`) instead of as refused. Removed, not set to None:
    `validated_at: None` IS the recorded refusal."""
    return {
        k: v
        for k, v in (public_config or {}).items()
        if k not in (VALIDATED_AT, VALIDATION_ERROR, GRANT_EXPIRED)
    }


#: kind -> its vendor check. Absent means "no vendor check from here", which is an answer.
#: Every checker takes the same two arguments — the secret, plus the repo a fine-grained PAT
#: must prove access to. A uniform signature is what keeps this a table: the alternative is a
#: branch here deciding what to pass.
_CHECKER = {
    GITHUB_PAT: _github_pat,
    ANTHROPIC_API_KEY: _anthropic_api_key,
}


def checkable(integration, execution_mode) -> bool:
    """Can this plane ask a vendor about this project's credential for `integration`?

    The same two rungs `POST /connections/{id}/validate/` refuses on, asked BEFORE the row is
    touched: no registry row for the integration (most of the catalog), or a row whose kind
    has no checker here (the Claude subscription, checked by driving the bundled CLI). It is
    the honest answer to "will that button work", and it is served to the surface so the
    button is not offered where it can only 400.

    Defined here rather than beside the routes because `_CHECKER` is the fact — a checker
    added below makes an integration checkable everywhere, with nothing else to remember.
    `validate(kind_for(i, m), secret) is None` is the same predicate said the expensive way,
    and `test_state.py` pins the two together.
    """
    return kind_for(integration, execution_mode) in _CHECKER
