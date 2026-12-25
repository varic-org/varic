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
    # Its box answers now; an offline one is listed, greyed, and never ticked by default.
    online: bool = True


class ChatProjectsOut(Schema):
    """The picker's Projects rows."""

    projects: list[ChatProjectRow]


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
    tokens_input: int | None = None
    tokens_output: int | None = None
    cost_usd: Decimal | None = None
    model_used: str | None = None
    attachments: list[AttachmentOut] = []
    # What this answer consulted, as the turn reported it (R410) — the RELOAD half of the
    # account. None is "this turn had no sources"; `{'used': []}` is "it had some and
    # consulted none". Twin of the orchestrator's field of the same name.
    sources: dict | None = None
    # A user message whose reply the person stopped: nothing was written for it.
    stopped: bool = False
    # The connections an answer read that this reader may not use: its content is not sent.
    hidden_by: list[str] = []


class MessageHighlightOut(Schema):
    id: str
    role: str
    content: str
    timestamp: str
    highlighted: bool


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
    # The composer's Sources picker (GENERAL_CHAT_SPLIT §2), PER SEND like `effort`.
    # Absent/None = every connection this project has, which is the shipped
    # default and what the picker shows all-on; a list = exactly those connection ids;
    # `[]` = none, so nothing is dialled and nothing about sources reaches the prompt. An
    # id that is not this project's is a pre-stream 400 naming it — the person ticked it.
    sources: list[str] | None = None
    # This turn's attachments (parity item 5.2). Persisted out-of-line against the
    # user message and folded into THIS turn's content blocks only — later turns
    # replay text alone, so nothing is re-sent per turn.
    attachments: list[AttachmentIn] = []
    # Minted by the sender, once per send, so it can stop this turn before it knows the
    # conversation (`chat_detach`). '' = a turn Stop can only name by its conversation.
    turn_key: str = Field('', max_length=64)


class CreateMessageRequest(Schema):
    conversation_id: str
    role: str
    content: str


class CreateMessageOut(Schema):
    id: str
    role: str
    content: str


class ChatStopRequest(Schema):
    # Either names the turn. `turn_key` is the one the send carried: all the app has for a
    # new conversation, whose id it learns only when the reply is done.
    conversation_id: str | None = None
    turn_key: str = Field('', max_length=64)


class ChatStopOut(Schema):
    # False when no turn of this conversation is running on a thread of its own: it
    # already ended, or it runs with its request (hosted) and ends when that is aborted.
    stopped: bool


class TranscribeOut(Schema):
    text: str
