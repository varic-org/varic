"""Putting a secret on the record that acts, and taking it off again.

The WRITE half of the seam. `store.py` next door is the READ half. This module replaces
`adopt.py`, and the difference is the whole of Step 6b: adoption existed to MOVE a secret
out of `ProjectCredential.github_token_enc` / `.anthropic_key_enc` onto a `Connection`.
Those columns are gone, so there is nothing to move from — a writer that landed in a column
and then mirrored itself would be keeping a store alive for the sake of its own mirror.

**The row written is the row that will act.** `preferred_rows` is the store's own ordering,
imported rather than re-derived: a writer that picks a different row from the resolver saves
the user's token onto a record nothing spends, reports success, and leaves them with the
same *"I fixed it and it did not take"* the consolidation exists to delete. One preference,
one place.

**R293 is untouched.** On a conflicted project the recorded winner is what `preferred_rows`
returns first, so a save lands on the credential that is already acting rather than on the
loser. Nothing here adds a second row to a project that already has one, and nothing merges
or deletes a row the user made on another screen — except `clear_secret`, which is the
explicit "remove this project's credential" opt-in and is meant to.
"""

from credentials_core import ANTHROPIC, ANTHROPIC_API_KEY, GITHUB, GITHUB_PAT, row_for

from .store import _connection_model, preferred_rows, scope_q

#: integration -> the kind a writer that names none stores for it. The Claude SUBSCRIPTION
#: token is the one secret written by naming its kind (`SUBSCRIPTION_FIELD` below).
KIND = {GITHUB: GITHUB_PAT, ANTHROPIC: ANTHROPIC_API_KEY}

#: integration -> the request field the secret arrives in, on BOTH cloud writers
#: (`PUT /credentials/` and `POST /projects/`).
#:
#: THE FIELD NAMES ARE PERMANENT; only their destination moved. django-ninja drops an
#: unknown field SILENTLY, so removing `github_token` from either schema would turn every
#: shipped client that sends one into a no-op that reports success — a credential the user
#: watched save and that was never stored anywhere.
#:
#: It lives here, with the writer, so the two endpoints cannot drift into accepting
#: different names; and reading a field through `getattr` off this table is also what keeps
#: the names off `test_no_direct_credential_reads`'s radar, which is correct rather than a
#: dodge: that gate exists to catch a read of a MODEL attribute, those attributes no longer
#: exist, and an AST cannot tell a Schema field from a column.
WRITABLE = {GITHUB: 'github_token', ANTHROPIC: 'anthropic_key'}

#: The request field a Claude subscription token arrives in on `PUT /credentials/`, and the
#: name that revokes it in `clear`. Not in `WRITABLE`: that table is one field per
#: integration, and this is Anthropic's second secret, on the same row as its API key.
SUBSCRIPTION_FIELD = 'claude_oauth_token'

#: What a project route answers a GitHub token or clear with (R617).
GITHUB_IS_THE_WORKSPACES = (
    'GitHub belongs to the workspace: connect or change it in Integrations. A project only '
    'picks its repository.'
)

#: The name a user would type by hand for a row created on their behalf. Provenance never
#: goes in a name (`credentials_core.provenance`): the name is what the user reads and edits
#: forever, and a row stamped "imported" reads as an artifact permanently.
_NAME = {GITHUB: 'GitHub', ANTHROPIC: 'Anthropic'}


def rung_for(project, integration, workspace):
    """(project, workspace) of the rung `integration` lives on: GitHub is the workspace's alone
    (R617), so a project names its workspace's; an AI account may be the project's own."""
    if integration == GITHUB and project is not None:
        return None, project.workspace
    return project, workspace


def _workspace_only(project, integration):
    """GitHub is managed in Integrations, on the workspace (R617): a project never writes or
    clears it. The project routes refuse first; reaching here is a caller's bug."""
    if integration == GITHUB and project is not None:
        raise ValueError(GITHUB_IS_THE_WORKSPACES)


def write_secret(project, integration, secret, kind=None, *, workspace=None, owner=None):
    """Store `secret` as this project's `integration` credential; return the row. `project`
    None stores the WORKSPACE's (a row with `project` NULL), owned by `owner`, the member who
    saved it.

    `kind` names WHICH of the integration's secrets it is and defaults to `KIND`'s. Other
    secrets already on the row are kept: an API key and a subscription token share one.

    Updates the row that acts, or creates one when there is none. A workspace GitHub token
    that REPLACES another is a different identity: the row takes the new owner (commits are
    authored as `row.owner`) and drops the old token's stamps. Assigned through the
    `secret_config` SETTER so the value is Fernet-encrypted — never touch `secret_config_enc`.
    """
    _workspace_only(project, integration)
    key = row_for(integration, kind or KIND[integration]).secret_key
    if project is not None:
        owner = project.owner
    rows = preferred_rows(project, integration, workspace)
    row = rows[0] if rows else None
    if row is None:
        row = _connection_model()(
            # A project's own row is its owner's; a workspace's is the member who saved it.
            owner=owner,
            project=project,
            workspace=project.workspace if project is not None else workspace,
            integration=integration,
            name=_NAME[integration],
            public_config={},
        )
    elif integration == GITHUB and (row.secret_config or {}).get(key) != secret:
        row.owner = owner or row.owner
        row.public_config = {}
    row.secret_config = {**(row.secret_config or {}), key: secret}
    row.save()
    return row


def clear_one_secret(project, integration, kind, *, workspace=None) -> bool:
    """Remove ONE of an integration's secrets from every row; True if anything went.

    For the integration that holds two (Anthropic: an API key and a subscription token),
    where revoking one must not take the other with it. A row left holding nothing is
    deleted, for `clear_secret`'s reason.
    """
    key = row_for(integration, kind).secret_key
    removed = False
    _workspace_only(project, integration)
    rows = _connection_model().objects.filter(scope_q(project, workspace), integration=integration)
    for row in rows:
        held = dict(row.secret_config or {})
        if key not in held:
            continue
        removed = True
        del held[key]
        if held:
            row.secret_config = held
            row.save()
        else:
            row.delete()
    return removed


def clear_secret(project, integration, *, workspace=None) -> bool:
    """Remove this project's `integration` credential entirely. True if anything went.

    Deletes the ROWS, not just their secret. A row kept for tidiness once its secret is gone
    is an identity the Integrations surface lists and the resolver offers, holding nothing —
    the "connected, but not really" state this screen exists to stop reporting. The caller
    asked for the project to have no such credential; that is what it now has.

    EVERY row, not only the preferred one. `clear` means "this project has no GitHub
    credential", and leaving a conflict's loser behind means the next resolution serves a
    token the user was told they had revoked. *"I removed my credential and it kept
    working"* is the sentence R292 exists to make impossible.
    """
    _workspace_only(project, integration)
    rows = _connection_model().objects.filter(scope_q(project, workspace), integration=integration)
    removed = rows.count()
    rows.delete()
    return bool(removed)
