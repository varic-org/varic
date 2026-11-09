"""The desktop's landing chats, kept here and synced to the hosted workspace as text.

On the desktop a workspace landing chat (no project) runs on this computer: the turn, its
keys and its files stay here, and this backend is its working copy and outbox. Hosted holds
the text, private to its author (`hosted_sync`). The app's own page carries it across through
the shell: this backend never calls hosted.

History is append-only with client ids given at birth, so a retry is a no-op and two devices
interleave by time. Only chats with no project sync; a project's chats never leave the computer.
"""

import json
import uuid

from django.db import transaction
from django.db.models import Q

from . import this_computer
from .models import DevToolsAttachment, DevToolsConversation, DevToolsMessage

MAX_MESSAGES = 200
MAX_BYTES = 1_000_000
#: A message over this never syncs: the call that carries it also carries the chat's id, title
#: and pin, and the page's JSON may spell a little longer than this one.
FITS = MAX_BYTES - 4096
ROLES = ('user', 'assistant')


class NotFound(Exception):
    pass


class Gone(NotFound):
    """The author deleted the chat on hosted: the computer's copy goes too, never re-sent."""


#: A message hosted is behind on: of a role that syncs (a refusal row never holds a chat back)
#: and one a sync can carry.
OWED = Q(synced=False, role__in=ROLES, too_big=False)
#: A landing chat hosted is behind on: its title or pin, or an owed message.
BEHIND = Q(synced=False) | Q(
    messages__synced=False, messages__role__in=ROLES, messages__too_big=False
)


def hosted_sync(user, workspace, data) -> dict:
    """Create or find the author's chat by its client id -- or, for a chat that began on
    hosted, its id -- and append the messages it does not hold yet."""
    if len(data.messages) > MAX_MESSAGES:
        raise ValueError(f'At most {MAX_MESSAGES} messages a sync.')
    cid = data.client_id
    named = Q(client_id=cid) | Q(id=cid)
    if DevToolsConversation.objects.filter(named).exclude(owner=user).exists():
        raise NotFound
    with transaction.atomic():
        conv = DevToolsConversation.objects.filter(named, owner=user).first()
        if conv is None:
            conv = DevToolsConversation.objects.create(
                owner=user, workspace=workspace, client_id=cid,
                title=data.title or '', pinned=bool(data.pinned),
            )  # fmt: skip
        elif conv.workspace_id != workspace.id or conv.project_id:
            raise NotFound
        elif conv.is_deleted:
            raise Gone
        else:
            # Only what changed on the computer: a rename or pin made here is not undone.
            if data.title is not None:
                conv.title = data.title
            if data.pinned is not None:
                conv.pinned = data.pinned
            conv.save(update_fields=['title', 'pinned', 'updated_at'])
        held = set(conv.messages.values_list('client_id', flat=True))
        for m in data.messages:
            if m.client_id not in held:
                _append(conv, m, client_id=m.client_id)
    return {'id': conv.id, 'synced': [m.client_id for m in data.messages]}


def _append(conv, m, **ids):
    msg = DevToolsMessage.objects.create(
        conversation=conv, role=m.role, content=m.content, model_used=m.model or None, **ids
    )
    # `timestamp` is auto_now_add: the time the message was written is set after.
    DevToolsMessage.objects.filter(pk=msg.pk).update(timestamp=m.created_at)
    for a in m.attachments:
        DevToolsAttachment.objects.create(conversation=conv, message=msg, name=a.name)


def landing(user, workspace):
    """This computer's landing chats under the active hosted workspace; none before one is
    pushed, as there is nowhere to sync them."""
    active = this_computer.active_workspace_id()
    if active is None:
        return DevToolsConversation.objects.none()
    return DevToolsConversation.objects.filter(
        owner=user, workspace=workspace, project__isnull=True, cloud_workspace_id=active
    )


def unsynced(user, workspace) -> list[dict]:
    """Every landing chat hosted is behind on: a title or pin changed here, unsynced messages
    (only the roles that sync: a refusal row never holds a chat back), or deleted here and not
    yet there. The title and pin ride along only while hosted is behind on them."""
    live = Q(is_deleted=False) & BEHIND
    rows = []
    for conv in landing(user, workspace).filter(live | Q(pending_delete=True)).distinct():
        msgs, too_big = ([], False) if conv.pending_delete else _outbox(conv)
        rows.append({
            'id': conv.id, 'client_id': conv.client_id,
            'cloud_workspace_id': conv.cloud_workspace_id,
            'title': None if conv.synced else conv.title,
            'pinned': None if conv.synced else conv.pinned,
            'cloud_id': conv.cloud_id, 'pending_delete': conv.pending_delete, 'messages': msgs,
            'too_big': too_big,
        })  # fmt: skip
    return rows


def _outbox(conv) -> tuple[list[dict], bool]:
    """The owed messages, and whether one was found too big to ever sync: that one is marked so,
    once, and stays here -- a chat it alone held behind is not listed again."""
    out, big = [], []
    for m in conv.messages.filter(OWED).prefetch_related('attachments'):
        row = {
            'client_id': m.client_id, 'role': m.role, 'content': m.content,
            'model': m.model_used or '', 'created_at': m.timestamp,
            'attachments': [{'name': a.name} for a in m.attachments.all()],
        }  # fmt: skip
        if len(json.dumps(row, default=str, ensure_ascii=False).encode()) > FITS:
            big.append(m.pk)
        else:
            out.append(row)
    if big:
        DevToolsMessage.objects.filter(pk__in=big).update(too_big=True)
    return out, bool(big)


def mark_synced(user, workspace, conversation_id, data) -> None:
    conv = landing(user, workspace).filter(id=conversation_id).first()
    if data.deleted:
        # Hosted holds no copy now, or never will (a fork of a teammate's chat, or one its author
        # deleted there): the copy here goes in this one write, and again is a no-op.
        if conv is not None:
            conv.delete()
        return
    if conv is None:
        raise NotFound
    # Held by hosted only if what was sent is still the chat's: a rename or pin made while
    # this sync was in flight goes next time. Nothing sent: hosted was not behind on it.
    if data.title is not None or data.pinned is not None:
        conv.synced = conv.synced or (data.title, data.pinned) == (conv.title, conv.pinned)
    conv.cloud_id = data.cloud_id
    # Deleted here while this sync was in flight: hosted holds a copy now, so it is told next.
    conv.pending_delete = conv.is_deleted
    conv.save(update_fields=['cloud_id', 'synced', 'pending_delete'])
    conv.messages.filter(client_id__in=data.client_ids).update(synced=True)


def import_hosted(user, workspace, data) -> uuid.UUID:
    """Bring a hosted chat here, or the messages of it this computer lacks. Its id is the
    local copy's client id, so a later sync lands in the same hosted chat."""
    active = this_computer.active_workspace_id()
    if active is None:
        raise NotFound
    with transaction.atomic():
        conv = landing(user, workspace).filter(cloud_id=data.cloud_id).first()
        if conv is None:
            conv = DevToolsConversation.objects.create(
                owner=user, workspace=workspace, cloud_id=data.cloud_id, client_id=data.cloud_id,
                cloud_workspace_id=active, title=data.title, pinned=data.pinned, synced=True,
            )  # fmt: skip
        held = conv.messages.values_list('cloud_message_id', 'client_id')
        known = {i for pair in held for i in pair if i is not None}
        for m in data.messages:
            if m.cloud_message_id in known or (m.client_id and m.client_id in known):
                continue
            ids = {'cloud_message_id': m.cloud_message_id, 'client_id': m.client_id, 'synced': True}
            _append(conv, m, **ids)
    return conv.id
