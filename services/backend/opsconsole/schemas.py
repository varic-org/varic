"""The ops console's response DTOs — the cross-project view's wire shape.

Split out of `api.py` at the 500-line ceiling. They are a clean seam: a leaf that
imports nothing from this package, so `api.py` keeps its whole surface by importing
them back and no caller has to know they moved.
"""

from ninja import Schema


class RunOut(Schema):
    id: int
    project_id: int
    project_name: str
    client: str
    status: str
    intelligence_level: str
    started_at: str | None = None
    completed_at: str | None = None
    created_at: str
    job_count: int


class RunJobSummaryOut(Schema):
    id: int
    status: str
    ticket_id: str  # DevToolsTicket PK is a CharField (e.g. 'BUG-42'), never an int
    claimed_at: str | None = None
    completed_at: str | None = None
    heartbeat_at: str | None = None
    lease_expires_at: str | None = None
    created_at: str


class RunJobDetailOut(RunJobSummaryOut):
    run_id: int | None = None
    project_id: int
    project_name: str
    has_log: bool = False
    log_uri: str = ''
    log_size_bytes: int | None = None
    log_stored_at: str | None = None


class BoxOut(Schema):
    """One box across every workspace. No token field of any kind: not the secret, not its hash,
    not its prefix -- the console identifies a box by name and workspace."""

    id: int
    name: str
    workspace_id: int | None = None
    workspace_name: str = ''
    runs_on: str = ''
    status: str  # online | offline | never_seen | disabled
    status_label: str
    enabled: bool
    os: str = ''
    last_seen_at: str | None = None
    observed_at: str | None = None
    agent_version: str = ''
    version_state: str = 'unknown'  # match | differs | incompatible | unknown (core.release.skew)
    runner_version: str = ''
    isolation_ok: bool = False
    disk_free_gb: int = 0
    max_concurrent: int
    running: int = 0
    queued: int = 0
    project_count: int = 0
    last_error: str = ''


class BoxAttentionOut(Schema):
    key: str
    subject: str
    workspace_name: str = ''
    status_label: str
    reason: str
    severity: str  # failed | stale | waiting


class BoxFleetOut(Schema):
    boxes: list[BoxOut]
    needs_attention: list[BoxAttentionOut]
    generated_at: str
    server_version: str = ''
    # Boxes whose reported release is not the server's: behind, ahead, or naming none.
    versions_differ: int = 0


class HostWorkRowOut(Schema):
    """One unit of box work. Its frames and result stay off this list."""

    id: int
    kind: str
    state: str
    project_id: int | None  # None: work with no project (an agent's)
    project_name: str
    workspace_name: str = ''
    box: str = ''
    attempt: int
    phase: str = ''
    error_kind: str = ''
    reason: str = ''
    cancel_requested: bool = False
    created_at: str
    claimed_at: str | None = None
    ended_at: str | None = None
    lease_expires_at: str | None = None
    waiting_seconds: int | None = None
