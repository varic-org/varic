"""A ticket's REST shape. Serves /tickets/*."""

from ninja import Schema


class TicketRow(Schema):
    id: str
    project_id: int = 0  # additive/defaulted
    agent: str = ''
    type: str
    status: str
    prerequisites: list[str]
    what_to_do: str
    acceptance_criteria: list[str]
    notes: str
    raw_markdown: str
    started_at: str | None
    conversation_id: str | None = None
    runner_branch: str = ''
    last_cost_usd: float | None = None
    last_turns: int | None = None
    last_run_note: str = ''
    # A done ticket whose review could not run: the reason, in one sentence (the vendor's
    # words when a vendor refused the review model). '' = reviewed, or not done.
    # Additive/defaulted.
    review_note: str = ''
    # A queued ticket the workspace's issue-key rule holds: why, before any model ran.
    held_reason: str = ''
    # A stop was asked for and the runner has not reported it yet. Additive/defaulted.
    stop_requested: bool = False
    # The pull request the ticket's latest run opened ('' when none: branch delivery, a
    # failure, an old runner). Additive/defaulted.
    pr_url: str = ''
    stream_id: int | None = (
        None  # Streams: the durable Stream (RunSession) this ticket belongs to. NULL = General.
    )
    domain_tag: str = (
        ''  # §2.3 computed bucket of the run's touched paths; stamped at completion, never typed
    )
    # §2.1: the SPA sorts boards by this, NOT by parsing the id — ids are lane-scoped
    # display strings (S7-003 / G12-001) and carry no global ordering. Additive/defaulted.
    created_at: str = ''
    # From the ticket's latest finished run (`devtools/api/delivery.py`); additive/defaulted.
    # 'failed' = the work is done and committed but its push or pull request was refused,
    # with the reason in `delivery_note`; 'delivered' = it is on GitHub; 'pending' = the work
    # is committed and its run is still going, the push comes when it ends; '' = nothing to say
    # (never ran, failed before delivery, or a project that delivers nowhere).
    delivery_state: str = ''
    delivery_note: str = ''
    # Why GitHub refused: branch_refused | push_refused | auth | network | pull_request |
    # other ('' when unknown). GitHub's own words, trimmed. The name the failed push used.
    delivery_failure_kind: str = ''
    delivery_server_text: str = ''
    delivery_tried_name: str = ''
    # What `last_cost_usd` is: 'plan' (Claude subscription usage, not money) or 'spend'
    # (billed per use to a key) -- by the vendor that RAN, not the project's Claude setting.
    cost_basis: str = ''


class NewTicketForm(Schema):
    id: str | None = None
    type: str
    prerequisites: list[str]
    what_to_do: str
    acceptance_criteria: list[str]
    notes: str
    conversation_id: str | None = None
    stream_id: int | None = (
        None  # Streams: the manual board "+ New ticket" path stamps the active stream.
    )


class TicketStatusPatch(Schema):
    current_status: str
    new_status: str


class TicketContentUpdate(Schema):
    what_to_do: str
    acceptance_criteria: list[str]
    notes: str
    prerequisites: list[str]
    runner_branch: str = ''
    status: str | None = None
    type: str | None = None
