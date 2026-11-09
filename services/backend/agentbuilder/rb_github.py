"""Which GitHub credential a builder run acts with, and whose byline it posts under.

Lifted verbatim out of `run_builder.py` (2026-08-22 file-size paydown). The R91/R92
resolution order it used to spell out by hand — an explicit connection, the shared
varic-bot when the project asked for it, then the project's own credential — now lives in
`credresolve`, which is the same order every other GitHub path on both planes takes. What
is left here is the GitHub CLIENT and the byline.

The lazy `api_workflow` import is gone with it. It existed only to reach `_github_token`
without closing the api_workflow -> run_builder loop; `devtools.credresolve` has no such
loop to close, so the fallback no longer needs an import hole to travel through.

The two helpers defined here call each other through `rb` (see rb_ns.py) rather
than directly, so `agentbuilder.run_builder` stays the ONE address every caller
and every future patch resolves on.
"""

from devtools.credresolve import OWN_ONLY, POST_REVIEW, github_token_for, resolved_github

from .integrations.github import GitHubClient, GitHubConnector
from .rb_ns import rb


def _github_resolver(project):
    """A per-run cache over "the connection this step NAMED".

    Through the resolver like every other path, so the tenancy scope and the
    empty-secret rule are the same ones the rest of the product uses — the id arrives
    from a stored workflow step, and an id belonging to another tenant must read nothing.
    The raise is unchanged in wording and in kind; what changed is that a missing row and
    a token-less row now produce the same one, which is the sentence a workflow author can
    act on either way.
    """
    cache = {}

    def resolve(cid):
        key = str(cid)
        if key in cache:
            return cache[key]
        token = github_token_for(project, connection_id=key)
        if not token:
            raise ValueError('this GitHub connection has no token set')
        cache[key] = GitHubConnector(GitHubClient(token))
        return cache[key]

    return resolve


def _purpose(posts_a_review):
    """The `review_identity` surface, named once. `Project.review_identity`'s own docstring
    scopes the shared varic-bot to *"posts review comments/reviews"*, so a review, a review
    comment and a reply to one may carry it — and a merge, a file read, a clone, a push and
    the runner's credential payload may not."""
    return POST_REVIEW if posts_a_review else OWN_ONLY


def _github_connector(project, cid=None, *, posts_a_review=False):
    """Resolve a GitHubConnector for this project, or None if it has no GitHub access.

    `posts_a_review` is the caller's fact and `_purpose` is the only translator into the
    resolver's vocabulary, so there is one place to read what the shared identity is for. It
    is False unless a caller says otherwise, and the callers that say otherwise all AUTHOR a
    GitHub conversation post: the approval gate's review, and the review / comment / reply
    action nodes. This connector also pushes branches, opens PRs, merges and reads files —
    those act as the project, because varic-bot is a byline the platform lends and not an
    identity a tenant may spend.

    BEHAVIOUR CHANGE (Step 4, R92): `review_identity == 'bot'` on a server with NO
    varic-bot token provisioned used to fall through to the project's own connection.
    It now refuses. That fallback posted a review under a name the user did not pick,
    which is the one failure R92 exists to prevent, and the ruling on it is explicit:
    there is never a fallback — if the user selects this and it cannot work, it fails.
    A refusal is recoverable; a published byline is not.

    The definition path also used to resolve GitHub ONLY via an agentbuilder `Connection`
    row, so a project that supplied GitHub credentials at CREATION time (they land in
    `ProjectCredential`) skipped the read AND posted nothing on approve, both silently.
    The resolver sees both records, so that hole is closed by construction rather than by
    a fallback bolted on after it.

    Returning None means "no GitHub access at all" — callers decide whether that is fatal.
    """
    if cid:
        return rb._github_resolver(project)(cid)
    token = github_token_for(project, purpose=_purpose(posts_a_review))
    return GitHubConnector(GitHubClient(token)) if token else None


def _bot_identity_token(project) -> str:
    """The shared varic-bot token IF this project asked to post as the bot AND the bot
    is provisioned on this server. '' otherwise — callers keep their existing precedence."""
    from django.conf import settings

    if (getattr(project, 'review_identity', 'account') or 'account') != 'bot':
        return ''
    return getattr(settings, 'VARIC_GITHUB_BOT_TOKEN', '') or ''


def no_github_access(project, doing: str) -> str:
    """Why `doing` (a review, a comment) cannot be posted, and the one fix. A project set to
    post as varic-bot has GitHub access of its own; it is the bot that is missing, and the
    fix is the Reviews setting -- not "Connect GitHub"."""
    if (getattr(project, 'review_identity', 'account') or 'account') == 'bot':
        return (
            f'{doing} — this project is set to post as varic-bot, which is not signed in '
            'here. Change Settings → Reviews to your GitHub account, or sign varic-bot in. '
            'Nothing was posted.'
        )
    return f'{doing} — this project has no GitHub access. Connect GitHub. Nothing was posted.'


IDENTITY_CONNECTION = "this project's GitHub connection"


def _posting_identity(project, cid=None, *, posts_a_review=False) -> str:
    """WHO a review posts as, as a short label for `posted_as` in the node outputs (R91).

    Read off the resolution that actually spent the token, never derived a second time:
    two surfaces that each work out who posted are two surfaces that can disagree about
    one run, and the byline is the thing the user checks.

    A row-backed identity keeps THIS surface's label rather than the connection's
    user-given name — `posted_as` is a byline, and "prod-github" tells a reviewer nothing
    about whose account posted. The two row-less identities (the legacy Settings secret
    and the shared bot) have no name of their own, so the resolver's label is the only
    truthful answer for them.

    Never raises: an identity we cannot determine is 'unknown', which must not be the
    thing that fails a post that already succeeded."""
    if cid:
        return IDENTITY_CONNECTION
    try:
        # THE SAME `purpose` THE POSTER USED, which is why the flag is an argument and not
        # a constant: `posted_as` on a review must say varic-bot and `read_as` on a file read
        # must not, and both are this one function. A byline naming an identity that did not
        # act is the one field a reviewer checks to find out who did.
        resolved = resolved_github(project, purpose=_purpose(posts_a_review))
    except Exception:
        return 'unknown'
    if resolved is None:
        return 'unknown'
    return IDENTITY_CONNECTION if resolved.connection_id is not None else resolved.source_label
