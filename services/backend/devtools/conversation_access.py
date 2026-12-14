"""Who may read a chat and who may continue it (R560) -- the ONE rule every chat route asks.

A chat belongs to a workspace; only its members reach it at all (the caller's project or
workspace check). Inside it a chat is PRIVATE to its author (`owner`) until shared. A shared
chat is read and copied by every member and continued by its author alone, so a write by
anyone else is a 403 that says how to carry on, while a private chat is a 404 to everyone
else -- its existence is not theirs to learn.

Scope is the caller's: `project` keeps the lookup inside that project (the project routes),
`workspace` inside that workspace (the workspace routes, which also reach a project's chat --
every member can open every project of the workspace).
"""

from django.core.exceptions import ValidationError
from django.db.models import Q
from ninja.errors import HttpError

from . import this_computer
from .models import DevToolsConversation

SHARED = DevToolsConversation.Visibility.SHARED
NOT_FOUND = 'Conversation not found'
AUTHOR_ONLY = (
    'Only the person who started this chat can continue it. Copy it to your chats to carry on.'
)


def readable_q(user, prefix=''):
    """The chats `user` may read, as a filter on a conversation (or, with `prefix`, on a row
    that points at one)."""
    return Q(**{f'{prefix}owner': user}) | Q(**{f'{prefix}visibility': SHARED})


def _here() -> Q:
    """On this computer, the active hosted workspace's chats alone: a project's by its
    project, a landing chat by its own tag (`this_computer`)."""
    return (
        Q(project__isnull=False) & this_computer.scope_q('project__')
        | Q(project__isnull=True) & this_computer.scope_q()
    )


def _scope(project, workspace) -> dict:
    if project is not None:
        return {'project': project}
    return {'workspace': workspace}


def listed(user, *, project=None, workspace=None):
    """The chats a list shows: a project's, or the workspace's with no project."""
    qs = DevToolsConversation.objects.filter(_here(), readable_q(user), is_deleted=False)
    if project is not None:
        return qs.filter(project=project)
    return qs.filter(workspace=workspace, project__isnull=True)


def conversation_or_404(
    user, conversation_id, *, project=None, workspace=None, write=False, landing=False
):
    """The chat, if `user` may read it -- and with `write`, continue or change it. `landing`
    keeps a workspace lookup to the workspace's own chats, never a project's."""
    qs = DevToolsConversation.objects.filter(
        _here(), **_scope(project, workspace), is_deleted=False
    )
    if landing:
        qs = qs.filter(project__isnull=True)
    qs = qs.filter(Q(project__isnull=True) | Q(project__deleted_at__isnull=True))
    try:
        conv = qs.select_related('owner').get(id=conversation_id)
    except (DevToolsConversation.DoesNotExist, ValidationError, ValueError, TypeError):
        raise HttpError(404, NOT_FOUND) from None
    if conv.owner_id == user.id:
        return conv
    if conv.visibility != SHARED:
        raise HttpError(404, NOT_FOUND)
    if write:
        raise HttpError(403, AUTHOR_ONLY)
    return conv


def source_conversation(project, conversation_id, user):
    """The chat a ticket was made from, with its stream -- None when there is none `user` may
    read, so a ticket never learns the lane of someone else's private chat."""
    if not conversation_id:
        return None
    try:
        return (
            DevToolsConversation.objects.filter(
                readable_q(user), id=conversation_id, project=project
            )
            .select_related('stream')
            .first()
        )
    except (ValidationError, ValueError, TypeError):
        return None


def author_name(user) -> str:
    return user.get_full_name().strip() or user.username
