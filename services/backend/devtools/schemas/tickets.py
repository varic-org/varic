"""A ticket's REST shape, plus the chat->ticket extraction shapes that
produce one. Serves /tickets/*, /chat/extract-ticket*, /chat/create-ticket/.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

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
    # Build provenance (CHAT_MODES_V1_PLAN §7). '' / None on an ordinary chat-extracted
    # ticket. These are ROUND-TRIPPED deliberately, not just stored: council precondition
    # #4 says provenance must never be silently dropped on schema skew, and the only way a
    # caller can KNOW it landed is to be told what landed. A newer client that sends
    # `plan_id` to an older control plane gets tickets back with these fields absent — the
    # loud signal that its provenance went nowhere — instead of a board full of tickets
    # claiming a plan they were never built from. Additive/defaulted; no CONTRACT_VERSION
    # bump (the ticket_titles precedent).
    plan_id: str = ''
    built_from_revision: int | None = None
    # From the ticket's latest finished run (`devtools/api/delivery.py`); additive/defaulted.
    # 'failed' = the work is done and committed but its push or pull request was refused,
    # with the reason in `delivery_note`; 'delivered' = it is on GitHub; 'pending' = the work
    # is committed and its run is still going, the push comes when it ends; '' = nothing to say
    # (never ran, failed before delivery, or a project that delivers nowhere).
    delivery_state: str = ''
    delivery_note: str = ''
    # Push under a different name (`api/deliver_as.py`), all additive/defaulted. Why GitHub
    # refused ('' on a legacy job): branch_refused | push_refused | auth | network |
    # pull_request | other. GitHub's own words, trimmed ('' when none). The name the failed
    # push used. The name a queued rename is pushing as ('' when none is).
    delivery_failure_kind: str = ''
    delivery_server_text: str = ''
    delivery_tried_name: str = ''
    delivery_pending_name: str = ''
    # What `last_cost_usd` is: 'plan' (Claude subscription usage, not money) or 'spend'
    # (billed per use to a key) -- by the vendor that RAN, not the project's Claude setting.
    cost_basis: str = ''


class DeliverAsIn(Schema):
    """Push a workstream's refused delivery under `branch`. `branch_template`: None = no
    pattern (for the check: derive and suggest one); a string = this pattern, previewed by
    the check and saved by the push only if it succeeds."""

    branch: str
    branch_template: str | None = None


class DeliverAsCheckOut(Schema):
    valid: bool
    detail: str | None = None
    suggested_template: str | None = None
    template_note: str | None = None
    # `branch_naming_preview._preview_branch`'s shape (the frontend's NamingBranchPreview).
    template_preview: dict | None = None
    # Saving the pattern is a project setting: the owner's or a workspace admin's.
    can_save_pattern: bool = False
    # The typed name carries an issue key: the "Require an issue key" rule it suggests,
    # `{pattern, required_in}`. Saving the pattern keeps it for Workspace settings › Naming.
    suggested_rule: dict | None = None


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


class ExtractTicketRequest(Schema):
    conversation_id: str
    # Build (chat modes §7): seed the extraction from a plan the human approved. The plan's
    # CURRENT bytes are PREPENDED as an authoritative block that says it supersedes the
    # transcript's copy — the transcript still holds the draft the model first wrote, and
    # without that sentence the stale copy wins whenever the user has edited the plan,
    # which is the whole point of the pane being an editor. '' = ordinary extraction.
    plan_id: str = ''
    # "Draft fix tickets": the id of the REVIEW message whose findings are the work to
    # draft. Its prose is prepended as the authoritative source, so the tickets are the
    # fixes and not a re-draft of the work that was reviewed. The plan wins when both are
    # sent; an id that is not a reply in this conversation seeds nothing.
    review_id: str = ''


class ExtractedTicket(Schema):
    local_id: str | None = None  # e.g. "$T1" — resolved to real ID by batch endpoint
    what_to_do: str
    acceptance_criteria: list[str]
    prerequisites: list[str]
    notes: str
    # An issue key the workstream's chat wrote for this work ('' = none; General chat: never).
    # `issue_offer`: the workstream has no implementing issue, so the draft offers to link it.
    issue_key: str = ''
    issue_offer: bool = False


class BatchCreateRequest(Schema):
    conversation_id: str
    tickets: list[ExtractedTicket]
    # Build (chat modes §7): the plan these drafts were extracted from. '' = an ordinary
    # chat extraction, byte-identical to before plans existed. When set, approving the
    # drafts IS the Build — it takes the conditional `built_at` stamp, snapshots the
    # approved bytes, and stamps every created ticket with `plan_id` +
    # `built_from_revision`.
    plan_id: str = ''
    # The revision the pane showed when Build was pressed; None from an older client.
    plan_revision: int | None = None


class ExtractSingleTicketRequest(Schema):
    conversation_id: str
    conversation_text: str


class ExtractSingleTicketResponse(Schema):
    success: bool
    is_duplicate: bool
    related_to: str | None = None
    suggestion: str | None = None
    extracted_ticket_id: str | None = None
    title: str | None = None
    ticket: ExtractedTicket | None = None


class CreateTicketFromExtractedRequest(Schema):
    extracted_ticket_id: str
    conversation_id: str


class CreateTicketFromExtractedResponse(Schema):
    ticket_id: str
    message_id: str


class CreatedTicketOut(Schema):
    id: str
    extracted_id: str
    title: str
    agent: str = ''
    type: str
    status: str
    created_at: str
