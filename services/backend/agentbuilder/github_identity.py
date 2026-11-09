"""Which GitHub identity acts, and how its failures are worded.

Split out of api_workflow: resolving the token that posts to a PR is a credential
decision, not a wire-up one, and it is reached from three places (the API, run_builder's
delivery path, devtools.api) rather than from an endpoint. Covered by
`test_github_identity.py`.

The Seam-1 invariant this serves: the graph never holds creds. A node names a capability;
the host-bound token is resolved here, at run time, and the identity it resolved to is
reported back so the user is never told a review posted under a name they did not pick.
"""

from ninja.errors import HttpError

from devtools.credresolve import POST_REVIEW, resolved_github
from devtools.models import Project

# The label `_github_token_and_identity` reports for the shared identity. Surfaced to the
# user as `posted_as` on review outputs (R91): a project posting under the SHARED identity is
# something its owner must be able to see without guessing. Byte-identical to
# `credresolve.store`'s `BOT_LABEL`, which is where it is produced now and is pinned by
# `devtools.tests.test_credresolve`.
#
# `IDENTITY_ACCOUNT` ("this project's GitHub account") lived beside it and is GONE. It named
# the one row-less identity a project could have of its own — the legacy `ProjectCredential`
# secret — and that is deleted (Step 6b). A project's own credential is always a connection
# now, so the byline for it is `rb_github.IDENTITY_CONNECTION`, and the only row-less
# identity left is the bot below. Keeping the constant would have left a label nothing can
# produce, which reads as a state the product can still be in.
IDENTITY_BOT = 'varic-bot (shared)'


def _github_token_and_identity(project: Project) -> tuple:
    """Resolve the token that posts to GitHub, honoring the project's `review_identity`,
    and report WHICH identity it resolved to.

      - 'account' (default): the project's OWN credential — its Integrations connection,
        or (until the columns retire) the secret still sitting in Settings.
      - 'bot': the shared varic-bot token (settings.VARIC_GITHUB_BOT_TOKEN).

    THE CHOSEN IDENTITY ACTS, OR THE CALL FAILS. There is deliberately NO cross-identity
    fallback in either direction. Both fallbacks that used to live here posted as somebody
    the user did not choose: 'bot' quietly became the human, and 'account' quietly became
    varic-bot. A review carries a name — silently swapping it is the exact surprise the
    identity work exists to remove, and it is worse than an error because the wrong name is
    already public by the time anyone notices.

    The refusal rule is now the RESOLVER'S (`credentials_core.resolve` selects a shared
    identity only for 'bot' and an own identity only for 'account', and returns None rather
    than crossing over), so this function's job is the two sentences a user reads. It no
    longer reads `ProjectCredential` — that is the whole point of Step 4: this path never
    consulted an Integrations connection at all, so a project whose token lived there was
    told to "connect GitHub" while its workflows posted fine.

    Returns (token, label). The label is the resolver's own `source_label`, not a second
    derivation of it — two surfaces that each work out who posted are two surfaces that can
    disagree about one run."""
    # POST_REVIEW: this is THE review-posting path, and the shared varic-bot identity exists
    # for exactly it. Every other consumer of the resolver defaults to the project's own
    # credential — `review_identity` is an owner-settable enum beside a free-text repo name,
    # so it may buy a byline and never a token anyone can carry off the box.
    resolved = resolved_github(project, purpose=POST_REVIEW)
    if resolved is not None:
        return resolved.value, resolved.source_label
    if (getattr(project, 'review_identity', 'account') or 'account') == 'bot':
        raise HttpError(
            409,
            'This project posts as varic-bot, but no varic-bot token is '
            'configured on the server (VARIC_GITHUB_BOT_TOKEN). Configure '
            'it, or set this project to post as its own GitHub account.',
        )
    raise HttpError(
        409,
        'Connect GitHub for this project to post as its own account '
        '(or set this project to post as varic-bot).',
    )


def _github_token(project: Project) -> str:
    """The token only — see _github_token_and_identity for the precedence rules."""
    return _github_token_and_identity(project)[0]


def _github_error_reason(exc) -> str:
    """Extract GitHub's human-readable reason from a GitHubError ('… 422 {json}')
    so the API returns a clean message instead of the raw status + JSON blob."""
    import json as _json
    import re

    raw = str(exc)
    m = re.search(r'\{.*\}', raw)
    if m:
        try:
            body = _json.loads(m.group(0))
            errs = body.get('errors') or []
            if errs:
                first = errs[0]
                reason = (
                    first
                    if isinstance(first, str)
                    else (first.get('message') or body.get('message') or raw)
                )
            else:
                reason = body.get('message') or raw
            return reason[:280]
        except Exception:
            pass
    return raw[:280]
