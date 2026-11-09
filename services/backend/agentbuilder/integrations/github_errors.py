"""What a failed GitHub response RAISES — and the sentence it carries.

Split out of `github.py` (the 500-line ceiling, and this is a real seam): every module in
the family raises these, and `github_repo.py` cannot import them from the parent without
a cycle. It is the family LEAF — it imports nothing else from the family.

The messages are the point, not the classes. `authored = True` on both concrete errors
marks them as human-written remedy copy, so the local engine scrubs them for token SHAPES
instead of collapsing them to 'AI service error (GitHubError)' — a collapse that shipped
three runs in a row while the real reason (a 406, "the diff exceeded the maximum number of
files") sat in a body nobody logged.

`github.py` re-exports every name here, so the ~20 call sites that import them from there
are unchanged.
"""

from __future__ import annotations


class GitHubError(RuntimeError):
    """Any non-success response from the GitHub API.

    `authored = True` because every message this class carries is composed HERE — our
    sentence, with the op, the status and GitHub's own one-line `message` interpolated —
    so the local engine scrubs it for token SHAPES only (`sanitize_authored`) instead of
    collapsing it to 'AI service error (GitHubError)'.

    That collapse was not hypothetical. `_raise_status`'s fallthrough built its message
    from `resp.text[:200]`, which with the op prefix is always past `sanitize_error`'s
    200-char limit, so the branch was STRUCTURALLY incapable of showing a reason: every
    non-401/403/404 failure read identically. A real 406 — "the diff exceeded the maximum
    number of files (300)" — shipped as 'AI service error (GitHubError)' three runs in a
    row, and the node-failure path logged nothing, so the body was gone too.
    Nothing interpolated here is secret; what is token-SHAPED is still redacted.
    """

    authored = True
    #: The HTTP status GitHub answered with (`_raise_status` sets it); None when the error
    #: is not an answer. `engine.approve_proposal` reads it: a 4xx is a refusal, nothing ran.
    status = None


class GitHubNotSent(GitHubError):
    """Refused HERE, before any request left: nothing can have run."""


def never_left(exc: Exception) -> bool:
    """Whether a failed `requests` call PROVABLY ended before the request was written: no
    connection to GitHub (or to the proxy in front of it) was ever made, so nothing can
    have run. `engine.did_not_run` reads it.

    Strict, because the classes lie. Read off what urllib3 raised underneath, never off the
    `requests` class: a server that hangs up AFTER reading the request through a proxy
    arrives as `ProxyError('Unable to connect to proxy')`, the same class and sentence as a
    proxy that was never reached. Only these count:

      - the socket never connected: refused, no route, the name did not resolve
        (`NewConnectionError`), or the connect timed out (`ConnectTimeoutError`) -- to
        GitHub, or to the proxy;
      - the proxy answered CONNECT with a refusal, so there was no tunnel to write into.

    Everything else -- reset or closed mid-call, a read timeout, a TLS failure, a body cut
    short -- may have been sent, and is False."""
    import requests
    from urllib3.exceptions import (
        ConnectTimeoutError,
        MaxRetryError,
        NewConnectionError,
        ProxyError,
    )

    if not isinstance(exc, requests.exceptions.ConnectionError) or not exc.args:
        return False
    cause = exc.args[0]
    reason = cause.reason if isinstance(cause, MaxRetryError) else None
    if isinstance(reason, ProxyError):
        inner = reason.original_error
        # http.client's `_tunnel`, and nothing else, raises this bare OSError.
        if type(inner) is OSError and str(inner).startswith('Tunnel connection failed'):
            return True
        reason = inner
    return isinstance(reason, (NewConnectionError, ConnectTimeoutError))


class GitHubMergeConflict(GitHubError):
    """merge_branches hit a 409 — the base branch moved; surfaced distinctly so
    callers can tell 'PR moved, re-run' apart from an infra/auth failure."""


class GitHubAccessError(GitHubError):
    """A 401/403/404 mapped to the ONE thing the user has to fix.

    `authored` marks the message as trusted human-written remedy copy: the local
    engine's failure path scrubs authored text for token SHAPES only instead of
    collapsing it to a generic string (agent_sdk.sanitize_authored)."""

    authored = True


def _gh_message(resp) -> str:
    """GitHub's OWN one-line reason for a failed response, trimmed to survive scrubbing.

    The raw body is JSON with an `errors` array and a `documentation_url`, which runs well
    past 200 chars and therefore past `sanitize_error`'s limit. Only `message` is worth
    showing, so that is what this returns — collapsed to one line and capped. Falls back to
    the raw text for a non-JSON body (an nginx 502 page), because a status with no reason
    still beats a type name.
    """
    msg = ''
    try:
        body = resp.json()
        if isinstance(body, dict):
            msg = str(body.get('message') or '').strip()
    except Exception:  # noqa: BLE001 — a non-JSON body must not cost us the status
        msg = ''
    if not msg:
        msg = (getattr(resp, 'text', '') or '').strip()
    msg = ' '.join(msg.split())
    return f'{msg[:140]}…' if len(msg) > 140 else msg


def _raise_status(op, resp, *, scope='repo', target=''):
    """Raise the right thing for a failed GitHub response, carrying its `status`."""
    err = _status_error(op, resp, scope, target)
    err.status = resp.status_code
    raise err


def _status_error(op, resp, scope, target):
    """The error for a failed GitHub response.

    Every 4xx used to read the same: `create_review o/r#1: 404 {"message":"Not Found"}`.
    A wrong credential, a credential missing a scope and a credential that simply cannot
    see the repo are three different fixes and were indistinguishable — this maps the
    status onto the action.

    The wording deliberately avoids the words token / credential / secret: the
    orchestrator's `sanitize_error` scrubs any message containing them down to a generic
    'AI service error', which is how the diagnosis got lost in the first place.
    """
    status = resp.status_code
    headers = getattr(resp, 'headers', None) or {}
    body = (getattr(resp, 'text', '') or '')[:200]
    if status == 401:
        return GitHubAccessError(
            f'{op} — GitHub rejected the sign-in (401). It is invalid, revoked or '
            'expired: re-enter GitHub access for this project.'
        )
    if status == 403:
        if str(headers.get('X-RateLimit-Remaining', '')) == '0' or 'rate limit' in body.lower():
            return GitHubAccessError(
                f'{op} — GitHub rate limit reached (403). Wait for the limit to reset, '
                'then run this again.'
            )
        return GitHubAccessError(
            f'{op} — GitHub refused (403): this sign-in lacks the {scope!r} scope. '
            f'Re-issue it with {scope!r} ticked, then run this again.'
        )
    if status == 404:
        return GitHubAccessError(
            f'{op} — GitHub cannot see {target or "that repository"} (404). Either it '
            f'does not exist, or this sign-in has no access to it; a private repo needs '
            f'the {scope!r} scope.'
        )
    return GitHubError(f'{op} — GitHub returned {status}: {_gh_message(resp) or body}')
