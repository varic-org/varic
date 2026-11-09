"""Every GitHub/Anthropic identity a cloud project can act as, as plain views.

Two sources, in the order the resolver takes them:

  1. `agentbuilder.Connection` rows — THE record for both secrets, on both planes.
  2. the shared varic-bot token from settings, GitHub only.

There used to be a third, between them: the `ProjectCredential.github_token_enc` /
`.anthropic_key_enc` columns. They are gone (Step 6b), and with them the reason
`ConnectionView.shared` had to distinguish a project's OWN row-less identity from the bot.
The distinction stays because it carries its own meaning — the bot is an identity a project
OPTS INTO, never one it falls through to — and blurring it would publish a review under a
name the user did not choose, which is what R92 is about.
"""

from django.conf import settings

# Which row acts is decided by `credentials_core`, not here — a plane with its own precedence
# is the defect this package exists to delete.
from credentials_core import (
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    GITHUB,
    GITHUB_PAT,
    ConnectionView,
    preference_key,
    recorded_winner_ids,
    row_for,
)

#: What the user is shown for the shared identity. Byte-identical to
#: `agentbuilder.github_identity.IDENTITY_BOT`, which is what the webhook path prints —
#: pinned by a test rather than by an import, because `devtools` importing `agentbuilder` at
#: module level closes the dependency loop.
BOT_LABEL = 'varic-bot (shared)'

#: The kinds this store serves on every deployment.
_SERVED = frozenset({GITHUB_PAT, ANTHROPIC_API_KEY})


def _serves(kind) -> bool:
    """Whether this store serves `kind` AT ALL. A Claude SUBSCRIPTION token only where
    `MODEL_ACCESS_SUBSCRIPTION_STORE` is on (the desktop profile; off on hosted until the
    owner turns it on). There it sits in the same encrypted `Connection.secret_config` as
    the API key, under its own registry `secret_key`, and only
    `facade.subscription_token_for` asks for it. Off, it is an absent capability: a token
    that reached a row some other way is still never read out."""
    return kind in _SERVED or (
        kind == ANTHROPIC_SUBSCRIPTION and settings.MODEL_ACCESS_SUBSCRIPTION_STORE
    )


def _connection_model():
    """Imported per-call, never at module level.

    `agentbuilder` imports `devtools` freely (models, crypto, api), so a module-level import
    the other way closes the loop and breaks app loading. Every other devtools -> agentbuilder
    reference in this tree is function-local for the same reason; `devtools/tasks/runs.py`
    is the precedent.
    """
    from agentbuilder.models import Connection

    return Connection


def scope_q(project, workspace=None):
    """The rows ONE rung owns: the project's own, or -- `project` None -- the workspace's
    (`project` NULL). Never a sibling project's: a key another project holds is not this
    workspace's key, and spending it is the defect CONTRACT.md D3 forbids. On this computer the
    workspace's rows are the active hosted workspace's (`this_computer`)."""
    from django.db.models import Q

    from .. import this_computer

    if project is not None:
        return Q(project=project)
    if workspace is None:
        return Q(pk__in=[])
    return Q(project__isnull=True, workspace=workspace) & this_computer.scope_q()


def preferred_rows(project, integration, workspace=None):
    """One rung's connections for `integration` (`scope_q`), MOST PREFERRED FIRST.

    A module function rather than a method because `write.py` needs the SAME answer: a
    writer that saves onto a row the resolver would not pick reports success and changes
    nothing the user can observe.

    Ordered explicitly here, and deliberately NOT by `Connection.Meta.ordering`
    (`['integration', 'name']`). That ordering exists to render a tidy list; using it to pick
    an IDENTITY makes preference alphabetical, and the resolver takes the first connection —
    so which credential acts would be decided by what the row is called, and would change the
    moment somebody renamed one. The Integrations layer was built for `prod-db` vs
    `analytics-db`, so users name rows freely: `My GitHub`, `Personal`, `Work`, `Zed` all
    sort after a `GitHub (from Settings)`. "The loser wins" is the exact bug this phase
    exists to delete.

    So: creation order, re-ranked by `credentials_core.preference_key` — the recorded
    conflict winner first, then rows the user made, then rows a backfill made, each group
    oldest-first. `pk` is the honest tiebreak within a group (the oldest row is the one that
    has been acting) and a rename cannot move it.
    """
    rows = list(
        _connection_model()
        .objects.filter(scope_q(project, workspace), integration=integration)
        .order_by('pk')
    )
    winners = recorded_winner_ids(row.public_config for row in rows)
    return sorted(rows, key=lambda row: preference_key(row.pk, row.public_config, winners))


class DjangoCredentialStore:
    """A `credentials_core.CredentialStore` over the cloud tables, bound to ONE rung: a
    project's own rows, or (`project` None) its workspace's. `facade._resolve` asks the
    project's store first, then the workspace's -- that order is the whole of D3.

    Bound at construction rather than per call because `secret(view, kind)` receives only a
    view. The shared bot has no row to read its secret back from, so the project has to live
    on the store or that rung cannot be served. `connections`' `project_ref` is therefore the
    Protocol's argument and not this store's input: both methods read `self.project`, so the
    halves cannot disagree. One project, one store.
    """

    def __init__(self, project, workspace=None):
        self.project = project
        self.workspace = workspace

    # ── the identities ────────────────────────────────────────────────────────

    def connections(self, project_ref, integration):
        rows = preferred_rows(self.project, integration, self.workspace)
        views = [self._row_view(row) for row in rows]
        bot = self._bot_view(integration)
        if bot is not None:
            views.append(bot)
        return views

    def _row_view(self, row):
        return ConnectionView(
            id=str(row.pk),
            integration=row.integration,
            name=row.name,
            public_config=dict(row.public_config or {}),
            # `resolve` is what drops a disabled view, for every rung including an explicitly
            # named one. Filtering here instead would make each store's omission a silent
            # credential leak; carrying the flag makes it one shared rule.
            enabled=row.enabled,
        )

    def _bot_view(self, integration):
        """The shared varic-bot identity. GitHub only — there is no shared Anthropic
        account, and there is deliberately no fallback TO it: a project gets the bot by
        choosing `review_identity = 'bot'`, never by running out of its own credentials."""
        if integration != GITHUB or not _bot_token():
            return None
        return ConnectionView(id=None, integration=GITHUB, name=BOT_LABEL, shared=True)

    # ── the secrets ───────────────────────────────────────────────────────────

    def secret(self, view, kind):
        if not _serves(kind):
            return None
        if view.shared:
            return _bot_token() if kind == GITHUB_PAT else None
        if view.id is None:
            return None
        return self._row_secret(view, kind)

    def _row_secret(self, view, kind):
        """Re-fetched by id AND rung. The scope is not belt-and-braces: `view.id`
        reaches `secret()` from whatever named it — a workflow step's stored config — and an
        id from another tenant must read nothing rather than that tenant's token.

        An UNDECRYPTABLE blob is absent, never fatal: `Connection.secret_config` swallows the
        `InvalidToken` and answers `{}`. That posture is load-bearing here rather than tidy —
        this store is on the claim-gate path (R127), so a secret that outlived its encryption
        key would 500 every claim for that project instead of failing the gate honestly. A
        key nobody can read is a key the project does not effectively have, and saying so is
        the answer a caller can act on.
        """
        row = (
            _connection_model()
            .objects.filter(
                scope_q(self.project, self.workspace), pk=view.id, integration=view.integration
            )
            .first()
        )
        if row is None:
            return None
        spec = row_for(view.integration, kind)
        return (row.secret_config or {}).get(spec.secret_key) if spec else None


def _bot_token():
    return (getattr(settings, 'VARIC_GITHUB_BOT_TOKEN', '') or '').strip()
