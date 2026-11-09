"""The desktop's landing chats reach the hosted workspace as text (`chat_sync`).

    hosted   POST /workspaces/{id}/conversations/sync/            -> {id, synced}
    desktop  GET  /workspaces/{id}/conversations/unsynced/        -> [row]
    desktop  POST /workspaces/{id}/conversations/{cid}/synced/    -> {ok}
    desktop  POST /workspaces/{id}/conversations/import/          -> {id}

Session auth and workspace membership on every route. Each is declared on both profiles so the
route table is one; the other profile answers 404. The app's page carries a row from
`unsynced/` to hosted through the shell and records the answer with `synced/`.
"""

from uuid import UUID

from django.conf import settings
from ninja.errors import HttpError

from .. import api, chat_sync
from ..schemas.chat_sync import ImportIn, SyncedIn, SyncIn, SyncOut, UnsyncedRow
from .members import _workspace_member_or_403

router = api.router


def _workspace(request, workspace_id, desktop: bool):
    if bool(getattr(settings, 'VARIC_HOST_TOKEN', '')) != desktop:
        raise HttpError(404, 'Not Found')
    return _workspace_member_or_403(request, workspace_id).workspace


def _found(fn, *args):
    try:
        return fn(*args)
    except chat_sync.Gone:
        raise HttpError(410, 'This chat was deleted on your Varic server.') from None
    except chat_sync.NotFound:
        raise HttpError(404, 'Conversation not found.') from None
    except ValueError as e:
        raise HttpError(400, str(e)) from None


@router.post('/workspaces/{workspace_id}/conversations/sync/', response=SyncOut)
def sync_conversation(request, workspace_id: int, data: SyncIn):
    workspace = _workspace(request, workspace_id, desktop=False)
    if len(request.body) > chat_sync.MAX_BYTES:
        raise HttpError(400, 'A sync carries at most 1 MB.')
    return _found(chat_sync.hosted_sync, request.user, workspace, data)


@router.get('/workspaces/{workspace_id}/conversations/unsynced/', response=list[UnsyncedRow])
def unsynced_conversations(request, workspace_id: int):
    return chat_sync.unsynced(request.user, _workspace(request, workspace_id, desktop=True))


@router.post('/workspaces/{workspace_id}/conversations/{conversation_id}/synced/')
def conversation_synced(request, workspace_id: int, conversation_id: UUID, data: SyncedIn):
    workspace = _workspace(request, workspace_id, desktop=True)
    _found(chat_sync.mark_synced, request.user, workspace, conversation_id, data)
    return {'ok': True}


@router.post('/workspaces/{workspace_id}/conversations/import/')
def import_conversation(request, workspace_id: int, data: ImportIn):
    workspace = _workspace(request, workspace_id, desktop=True)
    return {'id': _found(chat_sync.import_hosted, request.user, workspace, data)}
