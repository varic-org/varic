from django.db import models
from django.db.models import Q

from core.models import TimestampedModel

from ..accounts.workspace_membership import WorkspaceMembership

#: The code host a repository saved without one is on.
DEFAULT_REPO_HOST = 'github'


class Project(TimestampedModel):
    class IntelligenceLevel(models.TextChoices):
        LOW = 'low', 'Low'
        MEDIUM = 'medium', 'Medium'
        HIGH = 'high', 'High'

    class ModelAccess(models.TextChoices):
        API_KEY = 'api_key', 'API key'
        SUBSCRIPTION = 'subscription', 'Claude subscription'

    class AISource(models.TextChoices):
        WORKSPACE = 'workspace', 'Workspace AI'
        OWN = 'own', "This project's own keys"

    class ReasoningBankMode(models.TextChoices):
        OFF = 'off', 'Off'
        SHADOW = 'shadow', 'Shadow'
        ON = 'on', 'On'

    class DeliveryMode(models.TextChoices):
        PR = 'pr', 'Pull request'
        BRANCH = 'branch', 'Branch only'

    @staticmethod
    def access_q(user, prefix: str = '') -> Q:
        """The ONE definition of "this user may reach this project".

        Now purely a workspace question: you reach a project when you are an ACTIVE
        member of the workspace that holds it. There is no per-project visibility to
        consult — a project is IN a workspace rather than shared INTO one — and no
        owner clause, because the creator's own membership already covers them and a
        second clause would silently outlive their departure.

        Lives here rather than in each API module because it was duplicated across
        three routers, and a filter that must be repeated correctly in N places is a
        filter that will eventually be wrong in one of them. 63 call sites inherit
        workspace scoping from this one change.

        `prefix` walks in from a related model, e.g. `access_q(user, 'project__')`
        for a row that points at a Project. Callers must `.distinct()` — the
        membership join is multi-valued.
        """
        return Q(
            **{
                f'{prefix}workspace__memberships__user': user,
                f'{prefix}workspace__memberships__status': WorkspaceMembership.Status.ACTIVE,
                # Soft delete rides HERE, not on a custom default manager. This method is already
                # the single chokepoint 63 call sites funnel through, and its own docstring makes
                # the argument: a filter repeated in N places is one that will eventually be wrong
                # in one of them. A filtering default manager would ALSO become Django's
                # `_base_manager`, which is what resolves forward FKs — so `session.project` would
                # start raising DoesNotExist for a soft-deleted project, breaking the reaper and
                # every audit path that legitimately needs to see one. Paths that bypass access_q
                # (runner-token endpoints resolve the project from the token) carry their own
                # explicit guard; see next_job_v2 and runner_desired_state.
                f'{prefix}deleted_at__isnull': True,
            }
        )

    # Provenance, not power. Kept because ~50 sites stamp child rows (tickets,
    # conversations, streams) with `owner=project.owner`;
    # re-keying all of them to a workspace is a separate, much larger change. Access
    # is decided by access_q above, which no longer consults this column.
    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='owned_projects')
    # Nullable ONLY so the backfill migration can run in three steps. Every cloud
    # project has one; see migration 0079.
    workspace = models.ForeignKey(
        'Workspace',
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name='projects',
    )
    name = models.CharField(max_length=200)
    # The project's repository is host + full name: `repo_host` names the code host
    # (`devtools.code_hosts.HOSTS`), `github_repo` holds `owner/name` on it.
    github_repo = models.CharField(max_length=500)
    # '' exactly when there is no repository (`save`).
    repo_host = models.CharField(max_length=20, blank=True, default='', db_default='')
    # The last push-access check of the repository: unchecked while `repo_checked_at` is None.
    # `repo_reachable` False only on a recorded refusal, so an unreached check blocks nothing.
    repo_checked_at = models.DateTimeField(null=True, blank=True)
    repo_check_error = models.CharField(max_length=300, blank=True, default='', db_default='')
    repo_reachable = models.BooleanField(default=True, db_default=True)
    # Soft delete (2026-08-13). Set by delete_project, which asks the project's active box
    # units to stop. Purged for real by devtools.tasks.purge_deleted_projects, and never while a
    # unit is still RUNNING; credentials and runner tokens are destroyed as soon as none is, NOT
    # at purge time, so a long recovery window never means a long-lived secret.
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    # General-lane ticket counter (§2.1). THIS ROW IS THE ALLOCATION LOCK: an
    # allocator select_for_update()s the project, bumps this, and mints
    # G{project.pk}-{seq:03d} — dense and gap-free per project.
    general_ticket_seq = models.PositiveIntegerField(default=0)
    # Default branch the runner clones/branches off for this project (Epic B repo independence).
    default_branch = models.CharField(max_length=200, default='main')
    # Where `default_branch` came from: 'github' (the repo's own default), 'folder' (the local
    # folder's), 'user' (picked by a person), or '' -- never learned, so the column's 'main'
    # is a placeholder nothing may trust (`branch_truth`).
    branch_from = models.CharField(max_length=10, blank=True, default='')
    # When a person confirmed `default_branch` is the one setup runs on (`setup_branch`).
    branch_confirmed_at = models.DateTimeField(null=True, blank=True)
    # Per-project intelligence tier controlling runner model selection (PR 1: foundation).
    # DEPRECATED by `harness` — kept as claim-time fallback for projects that predate
    # harnesses (low→fast, medium→balanced, high→quality). Do not remove.
    intelligence_level = models.CharField(
        max_length=20,
        choices=IntelligenceLevel.choices,
        default=IntelligenceLevel.LOW,
    )
    # The user-configurable model bundle driving runner model selection. RESTRICT: a
    # harness assigned to any project cannot be deleted directly — but unlike PROTECT
    # it lets deleting a User cascade through both Project.owner and DevToolsHarness.owner
    # in one operation (a user's own harness on their own project must not block account
    # deletion). null ⇒ fall back to the intelligence_level→builtin mapping at claim time.
    harness = models.ForeignKey(
        'DevToolsHarness', null=True, blank=True, on_delete=models.RESTRICT, related_name='projects'
    )
    # The ONE box that runs this project's work. SET_NULL: a deleted box leaves the project
    # waiting for another, never deleted with it. A claim is scoped by this column.
    box = models.ForeignKey(
        'WorkerHost', null=True, blank=True, on_delete=models.SET_NULL, related_name='projects'
    )
    # How this project pays for Claude: a metered API key or the owner's Claude subscription
    # token (personal workspaces only). It IS `auth_mode` on the runner's credential fetch (C4).
    # `db_default`: the deploy migrates before the new code is up, and the code still
    # running then inserts rows without naming this column.
    model_access = models.CharField(
        max_length=12,
        choices=ModelAccess.choices,
        default=ModelAccess.API_KEY,
        db_default=ModelAccess.API_KEY,
    )
    # Whose AI accounts this project spends (Settings › AI). 'workspace': its workspace's alone,
    # whatever keys the project still holds. 'own': its own per provider, else the workspace's
    # (CONTRACT.md D3). '' = never chosen, and reads as 'own' when the project holds a key of
    # its own, else 'workspace' (`credresolve.ai_source`) -- which is also what it spends, since
    # a project with no key of its own falls through to the workspace's either way. Saving a
    # key on the project picks 'own' (`credresolve.use_own_keys`).
    ai_source = models.CharField(
        max_length=10, choices=AISource.choices, blank=True, default='', db_default=''
    )
    # The project's EXPLICIT model-provider choice ('' = infer from connected
    # credentials). Non-secret. Mirrors the desktop orchestrator's
    # store.Project.provider_pin: the desktop sends it for cloud projects too, and
    # a field the API accepts must round-trip, never be silently dropped
    # (the web_schemas.py workspace_id precedent). Validated against the model
    # catalog's provider set at the API layer.
    # RESOLVED 2026-08-12 (parity §5.1) — this is now READ, not just stored.
    # `devtools/harness_resolve.connected_providers_for` turns it into the provider
    # list every cloud resolution path takes: the claim (`api._harness_config`,
    # which re-points the harness row per vendor instead of shipping its columns
    # raw), the no-harness-FK fallback (the vendor builtin matching the pin, not
    # always `claude`), and cloud chat's empty-model default. A pin beats credential
    # presence and is deliberately NOT filtered by whether that credential is set —
    # a pinned project resolves to its own vendor's models and then fails loudly at
    # the credential check, rather than silently spending a key its owner chose
    # against. Still NOT read by: cloud chat EXECUTION and the inline workflow agent
    # node, which have no non-Anthropic runtime and refuse a non-anthropic pin
    # instead (see api._assert_chat_model / agentbuilder.run_builder).
    provider_pin = models.CharField(max_length=40, default='', blank=True)
    # The decision model the router and auto-approvals ask (devtools/decide.py); '' = automatic.
    decision_model = models.CharField(max_length=120, default='', blank=True)
    # Codebase-rulebook epic (M2): is auto-generation of the per-project rulebook on?
    # On → a ProjectRulebook(pending) row is created and the credential-gated scan fires.
    # Off → the runner injects nothing (_fetch_rulebook empty path); existing rows are kept.
    rulebook_enabled = models.BooleanField(default=True)
    # Setup-recipe epic: does this project work out how to run itself?
    # On  → a capture starts in the background when the project is created, and the recipe it
    #       earns is shared with the whole workspace.
    # Off → the How to run page offers to start one; nothing runs unasked.
    # Default ON, matching the rulebook checkbox it sits under in the create modal.
    setup_enabled = models.BooleanField(default=True)
    # Per-project ReasoningBank gating (safe-rollout slice):
    #   off    → no recall, no capture (no /runner/lessons/ calls at all).
    #   shadow → CAPTURE lessons + COMPUTE recall (record the "would-have-injected" set),
    #            but NEVER inject into worker/reviewer prompts. The produced PR/diff is
    #            byte-identical to off — the fleet learns invisibly and is measured.
    #   on     → full behavior (inject + capture + distill).
    # Default SHADOW: a freshly-merged ReasoningBank observes before it ever changes a PR.
    reasoningbank_mode = models.CharField(
        max_length=10,
        choices=ReasoningBankMode.choices,
        default=ReasoningBankMode.SHADOW,
    )
    # Per-project cloud delivery: after the runner pushes a run's branch, does it also
    #   pr     → open a GitHub PR (default; current behavior).
    #   branch → stop at the pushed branch — no PR. For teams that run their own review /
    #            PR process or just want the branch.
    # Only meaningful when the runner pushes to a remote (all cloud runs; a local project
    # only pushes with the github-creds opt-in). Pure-local runs never push, so it's a no-op.
    delivery_mode = models.CharField(
        max_length=10,
        choices=DeliveryMode.choices,
        default=DeliveryMode.PR,
    )
    # Route hints, `name=route` / bare route, comma/newline separated — the same format
    # the desktop orchestrator reads. Capped at 4 extra screens per extraction (D3).

    def effective_reasoningbank_mode(self) -> str:
        """Single source of truth for the per-run ReasoningBank mode, mirrored by the runner."""
        return self.reasoningbank_mode

    def save(self, *args, **kwargs):
        host = (self.repo_host or DEFAULT_REPO_HOST) if self.github_repo else ''
        if host != self.repo_host:
            self.repo_host = host
            fields = kwargs.get('update_fields')
            if fields is not None and 'repo_host' not in fields:
                kwargs['update_fields'] = [*fields, 'repo_host']
        super().save(*args, **kwargs)

    @property
    def repository(self) -> tuple[str, str]:
        """(host, full name), or ('', '') with no repository."""
        name = self.github_repo or ''
        return (self.repo_host or 'github', name) if name else ('', '')

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['-created_at']
