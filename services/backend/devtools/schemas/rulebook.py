"""The owner-facing codebase-rulebook view-model + mutation schemas (M3/M4),
plus the runner-facing scan lifecycle (claim / heartbeat / result).

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class RunnerRulebookOut(Schema):
    export: str = ''  # rendered CODEBASE_RULEBOOK.md text (empty when no rulebook/rules)
    export_hash: str = ''
    scan_state: str = 'none'
    last_scan_commit: str = ''
    # The structured responsive idiom profile (null when not detected) — the runner's hard
    # idiom-conformance gate needs the STRUCTURED shape (method/in_scope/confidence), not the
    # rendered markdown. Additive/defaulted → older runners ignore it (byte-behaviour-unchanged).
    responsive_profile: dict | None = None


class RulebookOut(Schema):
    system_md: str = ''
    user_md: str = ''
    export_cache: str = ''
    export_hash: str = ''
    scan_state: str = (
        'none'  # none | pending | scanning | ready | failed — UI disables rescan while in flight
    )
    # The sentence the UI renders VERBATIM beside the state. It is the only reason line there
    # is, so every state sends one — an empty string next to a spinner is the wedge again.
    scan_status: str = ''
    # SERVER-computed: pending, and nothing is alive to claim it. The browser cannot date the
    # queue. Absent ⇒ False ⇒ the rescan button stays disabled, which is the safe side.
    pending_stale: bool = False
    # The column is nullable; this is not. The UI renders a red banner from a non-empty value
    # and a fallback sentence from an empty one, so a null would banner nothing in red.
    scan_error: str = ''


class RulebookUserPatch(Schema):
    user_md: str


class NextScanOut(Schema):
    """Claimed codebase-rulebook scan job (M2). Empty `scan_id` ⇒ nothing to do."""

    scan_id: str = ''
    project_id: int = 0
    github_repo: str = ''
    default_branch: str = 'main'
    # Per-persona model pins from the project's RESOLVED harness (same dict the
    # job claim ships on NextJobOut.harness). The runner reads the 'auditor' slot
    # for the scan's model; additive + defaulted, so an older runner reading only
    # the four fields above is unaffected.
    agent_models: dict[str, str] = {}


class ScanResultIn(Schema):
    scan_id: str
    head_commit: str = ''
    cost_usd: float = 0.0
    ok: bool = True
    error: str = ''
    system_md: str = ''


class ScanHeartbeatIn(Schema):
    scan_id: str
