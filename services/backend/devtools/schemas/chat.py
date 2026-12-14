"""Conversations, messages, attachments and the plan pane -- everything the
chat surface reads or writes.

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from decimal import Decimal
from typing import Literal

from ninja import Field, Schema


class ChatProjectRow(Schema):
    """One of the workspace's other projects the Sources picker offers (`chat_projects`).
    `id` is what a tick sends: `project-<id>`, never a connection id."""

    id: str
    name: str
    repo: str
    # The Projects page's pill: 'cloud' | 'local' (`ExecutionModeBadge`).
    mode: str = 'cloud'
    # Its box answers now; an offline one is listed, greyed, and never ticked by default.
    online: bool = True


class ChatProjectsOut(Schema):
    """The picker's Projects rows, and the team server's name when it did not answer ('' when
    it did, or off the desktop) -- its cloud projects are missing from `projects` then."""

    projects: list[ChatProjectRow]
    unreached: str = ''


class ConversationSummary(Schema):
    id: str
    title: str
    latest_activity: str
    preview: str
    message_count: int
    model: str
    pinned: bool = False
    # Streams UX redesign: the LAST assistant message (~120 chars) for the Home
    # stream-card snippet ("what the agent last said") — `preview` is the FIRST user
    # message. Optional/additive (older or local backends may omit it; the frontend
    # falls back to `preview`). Populated only by the list endpoint.
    last_agent_snippet: str | None = None
    # The Sources picker's selection for this conversation (GENERAL_CHAT_SPLIT §2), so the
    # composer hydrates the checkboxes on open instead of re-ticking everything. NULL =
    # never narrowed (every connection); `[]` = none.
    sources: list[str] | None = None
    # R560: whose chat it is and who else may read it. `mine` False = a teammate's shared
    # chat, read-only here (copy it to continue). NULL `project_id` = a workspace chat.
    project_id: int | None = None
    visibility: str = 'private'
    mine: bool = True
    author: str = ''
    # Desktop landing chats (`chat_sync`): the hosted copy, and whether hosted is behind.
    cloud_id: str | None = None
    unsynced: bool = False


class ConversationTitlePatch(Schema):
    """Rename, re-source, or both. Both fields are OPTIONAL and only what the body
    actually carries is written — the picker PATCHes `sources` alone on a conversation
    whose title the person never touched, and a schema that required `title` would have
    made that send a rename to the empty string."""

    title: str | None = None
    sources: list[str] | None = None


class AttachmentOut(Schema):
    """Public shape of one stored attachment — metadata only, never the bytes.
    `url` is the serve-route the transcript renders; it is the SAME path the
    orchestrator emits (conversations.py), so one frontend drives both planes."""

    id: str
    kind: str
    media_type: str
    name: str
    size: int
    url: str


class MessageOut(Schema):
    id: str
    role: str
    content: str
    timestamp: str
    highlighted: bool = False
    extracted_ticket_id: str | None = None
    # Does a PLAN ROW actually exist for this message? The client used to decide by
    # decoding the metadata fence out of the bytes, but a fence only proves the model
    # emitted a plan — not that one was stored — so a reload minted a card whose pane
    # 404s (PR #451). Twin of the orchestrator's field of the same name.
    has_plan: bool = False
    tokens_input: int | None = None
    tokens_output: int | None = None
    cost_usd: Decimal | None = None
    model_used: str | None = None
    attachments: list[AttachmentOut] = []
    # What this answer consulted, as the turn reported it (R410) — the RELOAD half of the
    # account. None is "this turn had no sources"; `{'used': []}` is "it had some and
    # consulted none". Twin of the orchestrator's field of the same name.
    sources: dict | None = None
    # Why a Plan or Review turn came back without its card (the done frame's `shape_miss`),
    # so the notice survives a reload. None on every other turn.
    shape_miss: dict | None = None
    # A user message whose reply the person stopped: nothing was written for it.
    stopped: bool = False
    # The id the author's computer gave a synced landing-chat message (`chat_sync`).
    client_id: str | None = None


class MessageHighlightOut(Schema):
    id: str
    role: str
    content: str
    timestamp: str
    highlighted: bool
    extracted_ticket_id: str | None = None


class CompactionPoint(Schema):
    through_id: str
    summary: str


class ChatContextOut(Schema):
    """How full the picked model's window is (`chat_context.context`)."""

    used: int
    window: int | None = None
    threshold: int  # the whole prompt (instructions, tools, history) past which it summarises
    model: str
    model_label: str = ''  # the name the model picker shows
    compressed: bool
    compressed_pending: bool
    can_compress: bool
    compress_block: Literal['short', 'minimal'] | None = None


class ConversationContextOut(Schema):
    context: ChatContextOut | None = None  # None when it cannot be worked out here
    action: str  # 'compress' | 'restore' | 'none': what the next send does to the history


class ConversationCompressOut(Schema):
    context: ChatContextOut


class ConversationMessagesResponse(Schema):
    compaction_log: list[CompactionPoint] = []
    messages: list[MessageOut]
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens_used: int = 0
    total_cost_usd: float | None = None
    # For the conversation's own model; None when that model cannot be resolved here.
    context: ChatContextOut | None = None


class AttachmentIn(Schema):
    """One client-attached file/image for THIS turn — the orchestrator's wire shape
    (orchestrator/web_schemas.py::AttachmentIn), so the frontend sends one body to
    either plane. `data_b64` is the raw bytes, base64-encoded client-side."""

    kind: str
    media_type: str = ''
    name: str = ''
    data_b64: str = ''


class ChatRequest(Schema):
    conversation_id: str | None = None
    message: str
    model: str = ''  # '' = the project default (`chat_modes._resolve_chat_model`)
    # Per-message reasoning effort (FB-19 round 2). '' = unarmed — the request
    # carries no output_config and is byte-identical to before the field
    # existed. Validated against the model's catalog reasoning_levels
    # (_clean_effort); applied as output_config={'effort': ...} on the
    # Anthropic calls below.
    effort: str = ''
    # The composer's Sources picker (GENERAL_CHAT_SPLIT §2), PER SEND like `effort` and
    # `mode`. Absent/None = every connection this project has, which is the shipped
    # default and what the picker shows all-on; a list = exactly those connection ids;
    # `[]` = none, so nothing is dialled and nothing about sources reaches the prompt. An
    # id that is not this project's is a pre-stream 400 naming it — the person ticked it.
    sources: list[str] | None = None
    stream_id: int | None = (
        None  # Streams: new conversations are stamped to this stream (NULL = General)
    )
    # This turn's attachments (parity item 5.2). Persisted out-of-line against the
    # user message and folded into THIS turn's content blocks only — later turns
    # replay text alone, so nothing is re-sent per turn.
    attachments: list[AttachmentIn] = []
    # Minted by the sender, once per send, so it can stop this turn before it knows the
    # conversation (`chat_detach`). '' = a turn Stop can only name by its conversation.
    turn_key: str = Field('', max_length=64)
    # Chat mode (CHAT_MODES_V1_PLAN §2). PER-SEND and absent when unarmed, exactly like
    # effort: '' is today's turn, byte-identical. 'plan' is the only v1 value — anything
    # else is a PRE-STREAM 400 (_assert_chat_mode), never a mid-stream error frame and
    # never a silent downgrade while the UI's chip claims Plan. A mode is
    # PERMISSION-shaped, never persona-shaped (§1's standing invariant): it changes what
    # the turn may DO and what it must OUTPUT. A mode that is only a prompt flavour is a
    # skill, not a mode, and must not be added here.
    mode: str = ''


class CreateMessageRequest(Schema):
    conversation_id: str
    role: str
    content: str


class CreateMessageOut(Schema):
    id: str
    role: str
    content: str


class PlanOut(Schema):
    message_id: str
    title: str
    content: str
    revision: int
    # Always null on cloud (row-canonical — nothing is materialized). Present for shape
    # parity with the local plane, which puts a repo-relative path here.
    path: str | None = None
    # Always False/None on cloud: a row read either works or raises. Present because the
    # pane branches on them for local projects and must not need two parsers.
    degraded: bool = False
    degraded_reason: str | None = None
    built: bool = False
    # Cloud-only, additive: who saved last, so a 409 can say "Plan changed by X — reload".
    # '' when nobody has saved yet (the model's first draft has no human author).
    updated_by: str = ''


class PlanUpdateRequest(Schema):
    # The pane's explicit Save — the approval gesture, never autosave (§5).
    #
    # `content` is the WHOLE document: the editor holds all of it, and a patch format would
    # need a merge story this plane deliberately does not have.
    #
    # `base_revision` is the revision the pane loaded, and it is what turns "I am saving my
    # own edit" into a checkable claim rather than an assumption. Same field name and same
    # meaning as the local twin — one client shape for both planes.
    content: str
    base_revision: int
    # ACCEPTED AND IGNORED here, on purpose. The local twin needs it because its plan is
    # a FILE the user's editor can move underneath the pane without touching `revision`;
    # this plane is row-canonical, so `base_revision` already answers the same question
    # exactly. One client shape for both planes — the shared client sends it to whichever
    # host it is talking to, and the desktop orchestrator proxies it here verbatim, so
    # rejecting it would 422 every proxied save.
    base_content: str | None = None


class ChatStopRequest(Schema):
    # Either names the turn. `turn_key` is the one the send carried: all the app has for a
    # new conversation, whose id it learns only when the reply is done.
    conversation_id: str | None = None
    turn_key: str = Field('', max_length=64)


class ChatStopOut(Schema):
    # False when no turn of this conversation is running on a thread of its own: it
    # already ended, or it runs with its request (hosted) and ends when that is aborted.
    stopped: bool


class DevConsulRequest(Schema):
    conversation_id: str
    decision_statement: str | None = None


class TranscribeOut(Schema):
    text: str
