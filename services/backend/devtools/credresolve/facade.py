"""The two questions every caller actually asks.

Before this module there were four GitHub/Anthropic resolution chains producing THREE
different winners, plus eleven readers that consulted no chain at all and simply read a
column. Every one of them is now a call to `github_token_for` or `anthropic_key_for`, which
is the point: precedence cannot drift between call sites if no call site owns any.

WHY A FACADE AND NOT `resolve()` DIRECTLY. `credentials_core.resolve` takes a store, a plane
and an identity, because it is plane-agnostic and pure. Asking twenty-nine Django call sites
to assemble those correctly is asking twenty-nine chances to assemble them differently — and
"assembled it slightly differently" is the defect being deleted, not a new one. So the
assembly lives here, once.

THE REVERT SWITCH IS GONE (Step 6b). `CREDENTIAL_RESOLUTION=legacy` re-ordered the store so
the pre-consolidation `ProjectCredential` identity won. There is no such identity any more —
the columns are dropped — so the flag could only have inverted a preference between rungs
that no longer exist, which is worse than not having it: an operator would flip it during an
incident and observe nothing change.

`None` MEANS REFUSE, everywhere. There is no sentinel, no empty string, and no fallback
between identities. The one ordered step is CONTRACT.md D3's: the project's own rows, then
its workspace's (`rungs`) -- never a sibling project's. Past that, if the user selects this
and it cannot work, it fails. A caller that needs to explain the refusal to a user should ask
`resolved_github` and read `source_label`, not re-derive it.

THE PLANE IS CLOUD, whatever the workspace kind. `kind_for` asks where a credential is HELD,
and everything this store can serve is held here, where the only Anthropic credential that
exists is a metered API key. The subscription/api_key split is `Project.model_access`, read where a unit's
credential is served (`api/host_work.py`).
"""

from credentials_core import ANTHROPIC, CLOUD, GITHUB, SUBSCRIPTION, resolve

from .store import DjangoCredentialStore


def workspace_of(project, workspace=None):
    """The workspace a read is for: the one named, else the project's."""
    return workspace if workspace is not None else getattr(project, 'workspace', None)


def spends_own(project) -> bool:
    """Whether a project's own model accounts act at all. A project set to its workspace's AI
    (`Project.ai_source`) skips its own rung for every model credential; GitHub is not one."""
    return project is not None and getattr(project, 'ai_source', 'own') != 'workspace'


def rungs(project, workspace=None, integration=None):
    """The stores a read asks, in order: the project's own rows, then its workspace's. With no
    project, an integration (workspace-only), or a model credential on a project that spends its
    workspace's AI, the workspace's alone. Never a third: no sibling project, no other workspace."""
    if project is not None and integration != GITHUB and spends_own(project):
        yield DjangoCredentialStore(project)
    workspace = workspace_of(project, workspace)
    if workspace is not None:
        yield DjangoCredentialStore(None, workspace)


def _resolve(project, integration, connection_id=None, model_access=None, workspace=None):
    """CONTRACT.md D3: the project's own credential, else its workspace's, else None. Per
    rung, `credentials_core.resolve` decides which row acts and refuses a disabled one; a rung
    that refuses hands over to the next, so a project holding only a subscription token still
    spends the workspace's API key."""
    for store in rungs(project, workspace, integration):
        found = resolve(
            store,
            project,
            integration,
            CLOUD,
            connection_id=connection_id,
            model_access=model_access,
        )
        if found is not None:
            return found
    return None


def resolved_github(project, *, connection_id=None, workspace=None):
    """The acting GitHub identity, with provenance — or None to refuse.

    Callers that must SAY who acted (R92's `posted_as` / `read_as`) want this, not the bare
    token: `source_label` is the sentence the user reads, and deriving it a second time at
    the call site is how two surfaces come to disagree about the same run.
    """
    return _resolve(project, GITHUB, connection_id, workspace=workspace)


def token_for(project, integration, *, workspace=None):
    """The acting secret for `integration` in `project`, else its workspace; None to refuse."""
    resolved = _resolve(project, integration, workspace=workspace)
    return resolved.value if resolved else None


def github_token_for(project, *, connection_id=None, workspace=None):
    """The acting GitHub token, or None to refuse. `project` None: `workspace`'s."""
    resolved = resolved_github(project, connection_id=connection_id, workspace=workspace)
    return resolved.value if resolved else None


def resolved_anthropic(project=None, *, workspace=None):
    """The acting Anthropic credential, with provenance — or None to refuse.

    The symmetric twin of `resolved_github`, and here for the same reason: the credential
    STATUS projection has to read the validation stamps off the record that actually acts,
    and `connection_id` is the only thing that says which record that is. A caller that
    only wants to spend the key wants `anthropic_key_for`.
    """
    return _resolve(project, ANTHROPIC, workspace=workspace)


def anthropic_key_for(project=None, *, workspace=None):
    """The acting Anthropic API key, or None to refuse.

    A metered API key for every project, whatever its `model_access` — this is what chat,
    the model picker and the provider map spend, and a subscription token is not billable
    API access and must never be poured into any of them. The token has its own question
    below, asked only where a run's credential is handed over and by the gates that vouch
    for it.
    One chain with every other provider's (`keys.model_key`): project, then workspace.
    """
    from .keys import model_key

    return model_key(ANTHROPIC, project, workspace=workspace)


def subscription_token_for(project=None, *, workspace=None):
    """The Claude subscription token stored for the project, else its workspace, or None.

    Whether the project has CHOSEN to run on it is `project.model_access`, and that is the
    caller's question: this answers only "is one stored", so a status screen can say so
    before the choice is made.
    """
    resolved = resolved_subscription(project, workspace=workspace)
    return resolved.value if resolved else None


def resolved_subscription(project=None, *, workspace=None):
    """The stored Claude subscription token with the record that holds it, or None."""
    return _resolve(project, ANTHROPIC, model_access=SUBSCRIPTION, workspace=workspace)


def commit_author(project) -> tuple[str, str]:
    """`(name, email)` for a commit made on a box: the person whose GitHub connection pushes
    this project's work, else its owner -- the person whose own git identity a run on their Mac
    commits as. A box has no git identity of its own, and its agent invented one
    (`agent@varic.dev`, real box, 2026-09-27). `('', '')` when that person has no email: never a
    made-up address."""
    from .store import _connection_model, scope_q

    resolved = resolved_github(project)
    row = None
    if resolved is not None and resolved.connection_id:
        row = (
            _connection_model()
            .objects.filter(
                scope_q(project) | scope_q(None, project.workspace), pk=resolved.connection_id
            )
            .select_related('owner')
            .first()
        )
    user = row.owner if row is not None else project.owner
    email = (user.email or '').strip()
    if not email:
        return '', ''
    return (user.get_full_name().strip() or email.split('@')[0]), email


def has_github(project) -> bool:
    """Whether a GitHub credential resolves at all.

    Its own function because several callers gate on presence BEFORE doing work, and used to
    do it by testing `credential.github_token_enc` — a column check that cannot see a
    connection, which is why a connection-only project could not clone, could not list
    branches and could not submit an extension build.
    """
    return github_token_for(project) is not None
