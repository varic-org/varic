"""How full a chat's model window is, and summarising its history on request.

`GET …/conversations/{id}/context/?model=` answers for any model the person might pick, with
what sending to it would do to the history (`compress`, `restore`, `none`); `POST
…/compress/` summarises now, on the conversation's own model. A project's chat answers on its
project's routes, the workspace's own chat on the workspace's. `router` IS api.py's router, so
these routes register on import.
"""

from ninja.errors import HttpError

from .. import api, chat_compress, chat_context, chat_detach, conversation_access
from ..schemas import ConversationCompressOut, ConversationContextOut
from .conversations import _own
from .members import _workspace_member_or_403

router = api.router

TOO_SHORT = (
    'There is nothing older to summarise yet: the recent messages are always kept as they are.'
)


def _landing(request, workspace_id, conversation_id, write=False):
    workspace = _workspace_member_or_403(request, workspace_id).workspace
    return conversation_access.conversation_or_404(
        request.user, conversation_id, workspace=workspace, write=write, landing=True
    )


def context_of(conversation, model: str) -> dict:
    """`{context, action}` for `model`; a null context when it cannot be worked out here."""
    try:
        model, window = chat_context.resolve(
            conversation.project, conversation.workspace, model or conversation.model
        )
        context, plan = chat_context.context(conversation, model, window)
    except Exception:
        api.logger.exception('chat context unavailable for conversation %s', conversation.id)
        return {'context': None, 'action': 'none'}
    return {'context': context, 'action': chat_context.action(plan)}


def compress(conversation) -> dict:
    api._assert_conversation_writable(conversation)
    with chat_detach.claim(conversation.id):
        return _compress(conversation)


def _compress(conversation) -> dict:
    model, window = chat_context.resolve(
        conversation.project, conversation.workspace, conversation.model
    )
    overhead = chat_context.overhead_of(conversation)
    if not chat_compress.Plan(conversation, window, overhead).can_compress:
        raise HttpError(409, TOO_SHORT)
    before = list(conversation.compaction_log or [])
    try:
        api._build_messages_list(conversation, window=window, overhead=overhead, force=True)
    except chat_compress.Overflow:
        raise HttpError(409, chat_compress.NOT_SUMMARISED) from None
    if (conversation.compaction_log or []) == before:
        raise HttpError(409, chat_compress.NOT_SUMMARISED)
    return {'context': chat_context.context(conversation, model, window, overhead)[0]}


@router.get('/conversations/{conversation_id}/context/', response=ConversationContextOut)
def get_conversation_context(request, conversation_id: str, project_id: int, model: str = ''):
    return context_of(_own(request, conversation_id, project_id, write=False), model)


@router.post('/conversations/{conversation_id}/compress/', response=ConversationCompressOut)
def compress_conversation(request, conversation_id: str, project_id: int):
    return compress(_own(request, conversation_id, project_id))


@router.get(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/context/',
    response=ConversationContextOut,
)
def get_workspace_conversation_context(
    request, workspace_id: int, conversation_id: str, model: str = ''
):
    return context_of(_landing(request, workspace_id, conversation_id), model)


@router.post(
    '/workspaces/{workspace_id}/conversations/{conversation_id}/compress/',
    response=ConversationCompressOut,
)
def compress_workspace_conversation(request, workspace_id: int, conversation_id: str):
    return compress(_landing(request, workspace_id, conversation_id, write=True))
