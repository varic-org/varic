"""Schemas for the worker-box surface (`/host/*`) and the operator console (`/workers/*`).

Two audiences, one domain. The box speaks `Host*` with a WorkerHost bearer token; a
human speaks `Worker*` with a session. They are separated by auth, not by file, because
the thing they describe — one machine and what it may do — is the same thing.
"""

from typing import Literal

from ninja import Schema


class HostObservedIn(Schema):
    """What a box MEASURED about itself. Host-owned columns only.

    There is deliberately no `name`, `enabled`, `work_kinds` or `max_concurrent` here:
    those are control-plane columns, and a schema that cannot express them is a stronger
    guarantee than a handler that remembers not to read them.
    """

    agent_version: str = ''
    container_runtime: str = ''  # 'docker' | 'podman'
    runtime_version: str = ''
    # The probe result, measured on the box — never configured here. Free-form so a
    # sharper probe does not cost a migration.
    isolation: dict = {}
    disk_free_gb: int = 0
    workspace_root: str = ''
    last_error: str = ''
    #: The runner this agent starts for ticket and scan units (a git sha or a tag).
    runner_version: str = ''
    #: The highest box protocol this agent speaks.
    host_protocol: int = 1
    #: R797: this box's VARIC_PUBLIC_IP from its own host.env, '' for none.
    public_ip: str = ''
    #: R824: this box's VARIC_PRIVATE_ALLOW fingerprint, '' for none; None from an agent that
    #: predates it, which leaves the stored one alone.
    allow_digest: str | None = None


class HostObservedOut(Schema):
    """What the control plane decided, handed back so the box can LOG a refusal.

    A box that is disabled, or not granted the kind of work it was installed for, has
    to be able to say so in its own journal. Polling into silence is the failure this
    whole epic exists to end.
    """

    name: str
    enabled: bool
    work_kinds: list[str]
    max_concurrent: int
    poll_interval_s: int
    observed_interval_s: int
    host_protocol: int


class HostAssignmentRow(Schema):
    project_id: int
    name: str
    github_repo: str
    default_branch: str
    work_kinds: list[str]  # the per-edge override, else the host's


class HostAssignmentsOut(Schema):
    host: str
    enabled: bool
    work_kinds: list[str]
    projects: list[HostAssignmentRow]


class WorkerHostCreate(Schema):
    name: str
    work_kinds: list[str] = ['setup']
    #: The tenant. Omitted ⇒ a box that claims nothing until it is placed in one.
    workspace_id: int | None = None


class WorkerHostMinted(Schema):
    """The ONE response that carries the token. It is never read back."""

    id: int
    name: str
    token: str


class WorkerHostRow(Schema):
    id: int
    name: str
    enabled: bool
    work_kinds: list[str]
    max_concurrent: int
    # None = this box has never checked in. The console must SAY that rather than
    # render an empty row, which is indistinguishable from a box that is merely idle.
    last_seen_at: str | None = None
    observed_at: str | None = None
    agent_version: str
    container_runtime: str
    runtime_version: str
    disk_free_gb: int
    workspace_root: str
    isolation: dict
    last_error: str


# ── A workspace's boxes: what an admin and a member see ─────────────────────────


class BoxRow(Schema):
    """One box, as a workspace member sees it. NEVER a token: `token_prefix` is enough to
    match a row to a server's config, and it is all the control plane shows after enroll."""

    id: int
    name: str
    os: str
    online: bool
    last_seen_at: str | None = None
    is_default: bool
    enrolled: bool
    token_prefix: str
    # "This computer" (desktop): no install command, never the default, never removed.
    this_computer: bool = False
    # The release the box last reported, its server's, and how far apart (core.release.skew):
    # `unknown` until the box has reported at all.
    agent_version: str = ''
    server_version: str = ''
    version_state: Literal['match', 'differs', 'incompatible', 'unknown'] = 'unknown'


class BoxInstallOut(Schema):
    """The single-use command an admin copies. It carries an INSTALL token, never the box's."""

    box: BoxRow
    install_command: str
    expires_at: str


class BoxUninstallOut(Schema):
    uninstall_command: str


class BoxChoice(Schema):
    box_id: int


class MoveCleanup(Schema):
    """The old box removing its copy after a move. A NOTE, never a step the move waits on:
    `state` is `queued`, `running` or `failed`; `note` is the sentence to show as it is."""

    box_id: int | None = None
    box_name: str
    state: str
    online: bool
    note: str


class MoveBoxOut(Schema):
    """Where a project lives and where its latest move is. `state`: `idle`, `cloning` or
    `failed` (`reason` says why) -- a move is done once the project switched. `cleanup` is the
    old box's removal of its copy, when that is still pending or failed. `boxes` is every box
    it could move to."""

    box: BoxRow | None = None
    boxes: list[BoxRow]
    state: str
    target_box_id: int | None = None
    reason: str = ''
    cleanup: MoveCleanup | None = None
    can_move: bool


class BoxEnrollIn(Schema):
    install_token: str
    hostname: str = ''
    os: str = ''


class BoxEnrollOut(Schema):
    """The ONE response that carries the box's long-lived token."""

    token: str
    box_name: str
    host_protocol: int


class LocalProjectRow(Schema):
    """One project that runs on this computer, for the app that starts its runner."""

    id: int
    repo_path: str
    runner_token: str


class LocalBoxAsk(Schema):
    """The boxes whose agent the app has running."""

    live: list[int] = []


class LocalBoxRow(Schema):
    """The box agent's token for "This computer", for the app that starts the agent. Fresh
    on every answer; the only place it is ever in clear."""

    box_id: int
    token: str
