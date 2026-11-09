"""The desktop's landing chats, synced to the hosted workspace as text (`chat_sync`).

Every body forbids keys it does not name: a sync can carry no visibility, no project and no
file bytes -- an attachment is its name.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from ninja import Field, Schema
from pydantic import ConfigDict


class _Strict(Schema):
    model_config = ConfigDict(extra='forbid')


class AttachmentName(_Strict):
    name: str = Field(max_length=255)


class SyncMessageIn(_Strict):
    client_id: UUID
    role: Literal['user', 'assistant']
    content: str
    model: str = Field('', max_length=100)
    created_at: datetime
    attachments: list[AttachmentName] = []


class SyncIn(_Strict):
    client_id: UUID
    #: Absent: the title or pin did not change on the computer; hosted keeps its own.
    title: str | None = Field(None, max_length=255)
    pinned: bool | None = None
    messages: list[SyncMessageIn] = []


class SyncOut(Schema):
    id: UUID
    synced: list[UUID]


class ImportMessageIn(_Strict):
    cloud_message_id: UUID
    #: Set when the message was written on a computer and synced: it is already here then.
    client_id: UUID | None = None
    role: Literal['user', 'assistant']
    content: str
    model: str | None = Field('', max_length=100)
    created_at: datetime
    attachments: list[AttachmentName] = []


class ImportIn(_Strict):
    cloud_id: UUID
    title: str = Field('', max_length=255)
    pinned: bool = False
    messages: list[ImportMessageIn] = []


class SyncedIn(_Strict):
    #: None with `deleted`: a chat dropped here unsent (a fork, or one its author deleted on
    #: hosted).
    cloud_id: UUID | None = None
    client_ids: list[UUID] = []
    deleted: bool = False
    #: The title and pin the sync carried, None when it carried none: `synced` is set only while
    #: they are still the chat's.
    title: str | None = Field(None, max_length=255)
    pinned: bool | None = None


class UnsyncedMessage(Schema):
    client_id: UUID
    role: str
    content: str
    model: str
    created_at: datetime
    attachments: list[AttachmentName]


class UnsyncedRow(Schema):
    id: UUID
    client_id: UUID
    #: The hosted workspace the chat was made under: where the page sends it, whichever
    #: workspace the hosted session has active by then.
    cloud_workspace_id: int
    #: None once hosted holds them and nothing changed here since.
    title: str | None
    pinned: bool | None
    cloud_id: UUID | None
    pending_delete: bool
    messages: list[UnsyncedMessage]
    #: A message of it was found too big to ever sync on this listing: it stays here.
    too_big: bool
