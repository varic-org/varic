"""The workspace AI Chat's conversations, and sharing for every chat (R556, R560).

`/workspaces/{id}/conversations/` lists the chats with no project; the routes on one
conversation reach any chat of the workspace, a project's included, because every member can
open every project of it. Who may read or change one is `conversation_access`: a member, and
its author unless it is shared -- and a shared chat is read and copied, never continued.

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from django.core.exceptions import ValidationError

from .. import api, chat_detach, conversation_access, hidden_words
from ..models import DevToolsConversation, DevToolsMessage
from ..schemas import (
    ChatStopOut,
    ChatStopRequest,
    ConversationMessagesResponse,
    ConversationSummary,
    ConversationTitlePatch,
)
from .conversations import (
    delete_one,
    hidden,
    list_rows,
    messages_of,
    patch_one,
    pin_one,
    summary,
)
from .members import _workspace_member_or_403

router = api.router
SHARED = DevToolsConversation.Visibility.SHARED
PRIVATE = DevToolsConversation.Visibility.PRIVATE


def _conv(request, workspace_id, conversation_id, write=False):
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return conversation_access.conversation_or_404(
        request.user, conversation_id, workspace=workspace, write=write
    )


@router.get('/workspaces/{workspace_id}/conversations/', response=list[ConversationSummary])
def list_workspace_conversations(request, workspace_id: int):
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    listed = conversation_access.listed(request.user, workspace=workspace)
    return list_rows(request.user, listed)


@router.get(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/messages/',
    response=ConversationMessagesResponse,
)
def get_workspace_conversation_messages(request, workspace_id: int, conversation_id: str):
    return messages_of(_conv(request, workspace_id, conversation_id), request.user)


@router.patch(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/', response=ConversationSummary
)
def patch_workspace_conversation(
    request, workspace_id: int, conversation_id: str, data: ConversationTitlePatch
):
    return patch_one(request.user, _conv(request, workspace_id, conversation_id, True), data)


@router.patch(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/toggle-pin/',
    response=ConversationSummary,
)
def toggle_pin_workspace_conversation(request, workspace_id: int, conversation_id: str):
    return pin_one(request.user, _conv(request, workspace_id, conversation_id, True))


@router.delete('/workspaces/{workspace_id}/conversations/{conversation_id}/', response={204: None})
def delete_workspace_conversation(request, workspace_id: int, conversation_id: str):
    """Idempotent for its author: a chat already deleted (on the web, or by a retried sync from
    the desktop) is done, 204. Anyone else's, or one that never was, stays 404."""
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    try:
        gone = DevToolsConversation.objects.filter(
            id=conversation_id, owner=request.user, workspace=workspace, is_deleted=True
        ).exists()
    except ValidationError:
        gone = False
    if gone:
        return 204, None
    return delete_one(_conv(request, workspace_id, conversation_id, True))


def _visibility(request, workspace_id, conversation_id, visibility):
    conv = _conv(request, workspace_id, conversation_id, write=True)
    conv.visibility = visibility
    conv.save(update_fields=['visibility', 'updated_at'])
    return summary(conv, request.user)


@router.post(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/share/',
    response=ConversationSummary,
)
def share_conversation(request, workspace_id: int, conversation_id: str):
    """Every member of the workspace may now read and copy it; only its author posts."""
    return _visibility(request, workspace_id, conversation_id, SHARED)


@router.post(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/unshare/',
    response=ConversationSummary,
)
def unshare_conversation(request, workspace_id: int, conversation_id: str):
    return _visibility(request, workspace_id, conversation_id, PRIVATE)


@router.post(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/copy/',
    response=ConversationSummary,
)
def copy_conversation(request, workspace_id: int, conversation_id: str):
    """A new private chat for the caller holding this one's messages -- how a teammate carries
    on from a shared chat. Same project (or none), no workstream: the copy is the copier's
    own, not a post into someone's lane. Attachments stay with the original. An answer the
    copier may not see is copied as the sentence saying so."""
    source = _conv(request, workspace_id, conversation_id)
    copy = DevToolsConversation.objects.create(
        owner=request.user,
        workspace=source.workspace,
        project=source.project,
        title=source.title,
        model=source.model,
        sources=source.sources,
    )
    originals = list(source.messages.order_by('timestamp'))
    closed = hidden(request.user, source, originals)
    copies = DevToolsMessage.objects.bulk_create(
        [
            DevToolsMessage(
                conversation=copy,
                role=m.role,
                content=hidden_words.answer(closed[m.id]) if m.id in closed else m.content,
                tokens_input=m.tokens_input,
                tokens_output=m.tokens_output,
                cost_usd=m.cost_usd,
                model_used=m.model_used,
                sources=None if m.id in closed else m.sources,
                used_sources=[] if m.id in closed else m.used_sources,
            )
            for m in originals
        ]
    )
    # `timestamp` is auto_now_add, which a create overwrites: the order is put back after.
    for new, old in zip(copies, originals, strict=True):
        new.timestamp = old.timestamp
    DevToolsMessage.objects.bulk_update(copies, ['timestamp'])
    return summary(copy, request.user)


@router.post('/workspaces/{workspace_id}/chat/stop/', response=ChatStopOut)
def workspace_chat_stop(request, workspace_id: int, data: ChatStopRequest):
    """Stop the reply being written for one of the caller's workspace chats (`chat_stop`)."""
    conversation = None
    if data.conversation_id is not None:
        conversation = _conv(request, workspace_id, data.conversation_id, write=True).id
    key = (request.user.id, None, data.turn_key) if data.turn_key else None
    return {'stopped': chat_detach.stop(conversation, key)}
