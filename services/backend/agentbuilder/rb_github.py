"""Which GitHub credential a builder run acts with, and whose byline it posts under.

Which of the project's connections acts is `credresolve`'s; whether a comment goes out as
Varic instead is `github_voice.VoiceConnector`'s. What is left here is the GitHub client.

The helpers are reached through `rb` (see rb_ns.py) rather than directly, so
`agentbuilder.run_builder` stays the ONE address every caller and every patch resolves on.
"""

from devtools.credresolve import github_token_for, resolved_github

from .github_voice import IDENTITY_CONNECTION, VoiceConnector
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


def _github_connector(project, cid=None, *, posts_a_review=False):
    """A GitHubConnector for this project, or None if it has no GitHub access; the caller
    decides whether that is fatal.

    `posts_a_review`: the caller writes into a pull request's conversation (a review, a comment,
    a reply), which the workspace may have Varic sign. Everything else this connector does
    (merge, read) acts as the project. A step that NAMED a connection posts as that one."""
    if cid:
        return rb._github_resolver(project)(cid)
    token = github_token_for(project)
    if not token:
        return None
    client = GitHubClient(token)
    return VoiceConnector(client, project) if posts_a_review else GitHubConnector(client)


def no_github_access(doing: str) -> str:
    """Why `doing` (a review, a comment) cannot be posted, and the one fix."""
    return f'{doing} — this project has no GitHub access. Connect GitHub. Nothing was posted.'


def _posting_identity(project, cid=None) -> str:
    """WHO a read or a merge acted as, for the node outputs (R91). A post's byline is its
    connector's own (`github_voice.byline`).

    Never raises: an identity we cannot determine is 'unknown', which must not be the thing
    that fails a call that already succeeded."""
    if cid:
        return IDENTITY_CONNECTION
    try:
        resolved = resolved_github(project)
    except Exception:
        return 'unknown'
    if resolved is None:
        return 'unknown'
    return IDENTITY_CONNECTION if resolved.connection_id is not None else resolved.source_label
