"""Project CRUD.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema
from pydantic import model_validator


class DecisionOption(Schema):
    id: str
    provider: str
    label: str
    model: str


class ProjectOut(Schema):
    id: int
    name: str
    github_repo: str
    repo_host: str = ''
    default_branch: str
    intelligence_level: str
    harness_id: str | None = None
    harness_name: str | None = None
    rulebook_enabled: bool
    setup_enabled: bool = True
    reasoningbank_mode: str = 'shadow'
    delivery_mode: str = 'pr'
    # Its WORKSPACE's naming, read-only here: a project inherits it and overrides nothing.
    # '' = the built-in default; see Workspace.branch_template.
    branch_template: str = ''
    pr_title_template: str = ''
    commit_template: str = ''
    workspace_id: int | None = None
    workspace_name: str | None = None
    # Where the workspace's cloud work runs ('box' | 'fleet' | 'held'); '' with no workspace.
    # Settings reads it to keep a box project's token off screen: the box connects itself.
    runs_on: str = ''
    is_owner: bool = True
    # Explicit model-provider choice; '' = infer from connected credentials.
    provider_pin: str = ''
    decision_model: str = ''
    # What decision_model may be besides '' (Automatic) and llm:<provider>/<model>.
    decision_options: list[DecisionOption] = []
    # A project on this computer: the folder it works in ('' anywhere else).
    folder: str = ''
    # How the project pays for Claude: 'api_key' | 'subscription'.
    model_access: str = 'api_key'
    # Whose AI accounts it spends: 'workspace' | 'own' (`credresolve.ai_source`).
    ai_source: str = 'own'
    # Its agents' names: Delete asks what becomes of them in its one dialog.
    agents: list[str] = []
    # The ones its card lists: all of them but the app's own ready-to-chat General.
    card_agents: list[str] = []
    created_at: str
    updated_at: str


class ProjectCreate(Schema):
    name: str
    # Deferred for LOCAL creates (twins-always): a twin registers before the
    # checkout has a remote, and the reconciler backfills the repo when one
    # appears. '' always, never None — a None would 500 ProjectOut and
    # ExtensionSiteOut, both of which type it str. Cloud creates still require it
    # (validator below): a cloud run clones from this field.
    github_repo: str = ''
    # The code host `github_repo` is on (`devtools.code_hosts.HOSTS`).
    repo_host: str = 'github'
    anthropic_key: str | None = None
    # Non-Anthropic provider API keys at CREATE time, {provider: key} — 'openai'
    # today. Same shape as CredentialWriteIn so a key set during create and a key
    # set later go to exactly one place. BOTH surfaces post here: the web app, and
    # the desktop app whenever the project's execution mode is cloud.
    provider_keys: dict | None = None
    # WHICH AI BUILDS THIS PROJECT, chosen at create. Absent here until 2026-09-25, which
    # meant a cloud project was ALWAYS born with harness=NULL however the form was filled
    # in — and NULL read as `claude` at claim time (since retired), so a project set
    # up for ChatGPT was refused for a missing ANTHROPIC key. `ProjectPatch` has always
    # carried the field; only the create path could not express it.
    # None = not provided (fall back to the tier mapping); a value is validated against the
    # caller's visible harnesses in `create_project`.
    harness_id: str | None = None
    rulebook_enabled: bool = True
    setup_enabled: bool = True
    app_env: dict[str, str] | None = None
    # Optional: defaults to the caller's active workspace. Present so a client can be
    # explicit, never so it can reach one it is not an ACTIVE member of.
    workspace_id: int | None = None
    # Explicit model-provider choice ('' = infer). The desktop orchestrator sends
    # this for cloud projects (web_schemas.ProjectCreateIn) — a field the API
    # accepts must round-trip, never be silently dropped.
    provider_pin: str = ''
    # 'api_key' | 'subscription'. None = the subscription where allowed (a personal project
    # with a folder), else api_key.
    model_access: str | None = None
    # Personal workspace: the absolute folder on this computer to read code from
    # (`devtools/local_box.py`). A team workspace ignores it: it never opens a client's path.
    repo_path: str = ''
    # With `repo_path` only: the branch new work starts from, when the client knows better
    # than the folder. Absent, the folder is asked (`local_box.attach`). `ProjectPatch`
    # carries the same field for every project.
    default_branch: str | None = None

    @model_validator(mode='after')
    def _source_for_kind(self):
        from ..local_box import on_this_computer

        if on_this_computer():
            if not (self.repo_path or '').strip():
                raise ValueError('repo_path is required for a project on this computer')
        elif not (self.github_repo or '').strip():
            raise ValueError('github_repo is required for team projects')
        return self


class ProjectPatch(Schema):
    name: str | None = None
    default_branch: str | None = None
    intelligence_level: str | None = None
    harness_id: str | None = None
    rulebook_enabled: bool | None = None
    setup_enabled: bool | None = None
    delivery_mode: str | None = None
    # None = not being updated; '' = explicit clear back to inference.
    provider_pin: str | None = None
    # '' = automatic (devtools/decide.py); None = not being updated.
    decision_model: str | None = None
    # 'workspace' | 'own' (Settings › AI); None = not being updated.
    ai_source: str | None = None
    # 'api_key' | 'subscription'; None = not being updated.
    model_access: str | None = None


class NamingPreviewIn(Schema):
    """A dry-run of the naming templates, for Workspace settings › Naming. All fields in
    one request — the pane renders them together, so one debounced round trip is one abort
    to reason about instead of several."""

    branch_template: str = ''
    pr_title_template: str = ''
    commit_template: str = ''


class WorkspaceNamingIn(Schema):
    """Workspace settings › Naming. '' clears a field back to the built-in default."""

    branch_template: str = ''
    pr_title_template: str = ''
    commit_template: str = ''
    require_issue_key: bool = False
    issue_key_pattern: str = ''
    issue_key_required_in: list[str] = []
    # The connected tracker (`integrations.tracker` id) Varic reads and creates issues in, and
    # where new ones go there (a Jira project key, a Linear team, a repository). '' = none.
    issue_tracker: str = ''
    issue_tracker_scope: str = ''
    # Workflows and agents may create and comment on issues there without an approval.
    agents_create_issues: bool = True


class IssueTrackerFillIn(Schema):
    """The New-workstream dialog's one question, answered: the tracker and where its new
    tickets go. Stored only while the workspace has none (`trackers.fill_empty`)."""

    tracker: str
    scope: str = ''


class StreamIssueIn(Schema):
    issue_key: str


class GitHubIdentityOut(Schema):
    """Who Varic acts as on GitHub for every project in a workspace."""

    identity: str  # varic | account


class InstallPageOut(Schema):
    url: str


class VaricOnGitHubOut(Schema):
    """Whether Varic can act on this project's repository now (`devtools/varic_github.py`)."""

    state: str  # ready | not_configured | not_connected | no_push | not_installed | no_permission | unknown
    reason: str = ''  # `state` in words, '' when ready
    repo: str = ''
    account_login: str = ''  # the connected account's GitHub login, '' when not known
