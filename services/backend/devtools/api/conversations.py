"""Conversation list, patch, pin, delete and messages.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import json

from django.db.models import Count, Max, OuterRef, Subquery
from django.db.models.functions import Coalesce, Substr
from django.utils import timezone
from ninja.errors import HttpError

from .. import api, chat_context, chat_output, connection_scope, conversation_access
from ..models import DevToolsConversation, DevToolsMessage
from ..schemas import (
    AttachmentOut,
    CompactionPoint,
    ConversationMessagesResponse,
    ConversationSummary,
    ConversationTitlePatch,
    MessageOut,
)

router = api.router


def _listed(qs):
    """A list row's facts as annotations: one query for the whole list, never a transcript."""
    msgs = DevToolsMessage.objects.filter(conversation=OuterRef('pk'))

    def head(role, order, n):
        first = msgs.filter(role=role).order_by(order).annotate(head=Substr('content', 1, n))
        return Subquery(first.values('head')[:1])

    last_used = msgs.filter(role='assistant').order_by('-timestamp').values('used_sources')[:1]

    return qs.select_related('owner').annotate(
        latest_activity=Coalesce(Max('messages__timestamp'), 'created_at'),
        n_messages=Count('messages'),
        first_user=head('user', 'timestamp', 81),
        # Room for the snippet's leading whitespace, which is stripped before it is cut.
        last_agent=head('assistant', '-timestamp', 400),
        last_agent_used=Subquery(last_used),
    )


def summary(conv, user, closed=None) -> ConversationSummary:
    """One list row; a conversation not read through `_listed` is read again through it.
    `closed`: the connection ids `user` may not use, when the caller read them for a page."""
    if not hasattr(conv, 'n_messages'):
        conv = _listed(DevToolsConversation.objects.filter(pk=conv.pk)).get()
    raw = conv.first_user or ''
    preview = (raw[:80] + '…') if len(raw) > 80 else raw or 'Empty conversation'
    agent_raw = (conv.last_agent or '').strip()
    if conv.owner_id != user.id:
        used = _used(conv)
        if connection_scope.blocked(user, used) if closed is None else closed & set(used):
            agent_raw = ''
    return ConversationSummary(
        id=str(conv.id),
        title=conv.title,
        latest_activity=conv.latest_activity.isoformat(),
        preview=preview,
        message_count=conv.n_messages,
        model=conv.model,
        pinned=conv.pinned,
        last_agent_snippet=((agent_raw[:120] + '…') if len(agent_raw) > 120 else agent_raw) or None,
        sources=conv.sources,
        project_id=conv.project_id,
        visibility=conv.visibility,
        mine=conv.owner_id == user.id,
        author=conversation_access.author_name(conv.owner),
    )


def list_rows(user, qs) -> list[ConversationSummary]:
    rows = list(_listed(qs).order_by('-pinned', '-latest_activity'))
    used = {i for c in rows if c.owner_id != user.id for i in _used(c)}
    closed = connection_scope.blocked(user, used)
    return [summary(conv, user, closed) for conv in rows]


@router.get('/conversations/', response=list[ConversationSummary])
def list_conversations(request, project_id: int):
    project = api.get_project_or_404(request, project_id)
    return list_rows(request.user, conversation_access.listed(request.user, project=project))


def patch_one(user, conv, data: ConversationTitlePatch) -> ConversationSummary:
    # ONLY WHAT THE BODY CARRIES. `model_fields_set` is what tells an omitted field from an
    # explicit null: the Sources picker PATCHes `sources` alone, and writing `title` from
    # its default would silently rename that conversation to ''.
    sent = data.model_fields_set
    if 'title' in sent and data.title is None:
        raise HttpError(400, 'title must not be null')
    fields = ['updated_at']
    if 'title' in sent:
        conv.title = data.title
        fields.append('title')
    if 'sources' in sent:
        # NULL = never narrowed (every connection); a list = exactly those ids.
        conv.sources = data.sources
        fields.append('sources')
    conv.save(update_fields=fields)
    return summary(conv, user)


def pin_one(user, conv) -> ConversationSummary:
    conv.pinned = not conv.pinned
    conv.save(update_fields=['pinned', 'updated_at'])
    return summary(conv, user)


def delete_one(conv):
    conv.is_deleted = True
    conv.deleted_at = timezone.now()
    conv.save(update_fields=['is_deleted', 'deleted_at', 'updated_at'])
    return 204, None


def _own(request, conversation_id, project_id, write=True):
    project = api.get_project_or_404(request, project_id)
    return conversation_access.conversation_or_404(
        request.user, conversation_id, project=project, write=write
    )


@router.patch('/conversations/{conversation_id}/', response=ConversationSummary)
def patch_conversation(
    request, conversation_id: str, data: ConversationTitlePatch, project_id: int
):
    return patch_one(request.user, _own(request, conversation_id, project_id), data)


@router.patch('/conversations/{conversation_id}/toggle-pin/', response=ConversationSummary)
def toggle_pin_conversation(request, conversation_id: str, project_id: int):
    return pin_one(request.user, _own(request, conversation_id, project_id))


@router.delete('/conversations/{conversation_id}/', response={204: None})
def delete_conversation(request, conversation_id: str, project_id: int):
    return delete_one(_own(request, conversation_id, project_id))


@router.get('/conversations/{conversation_id}/messages/', response=ConversationMessagesResponse)
def get_conversation_messages(request, conversation_id: str, project_id: int):
    return messages_of(_own(request, conversation_id, project_id, write=False), request.user)


def _used(conv) -> list:
    """A JSON list read through a subquery may come back as text."""
    used = conv.last_agent_used
    return (json.loads(used) if isinstance(used, str) else used) or []


def hidden(user, conversation, messages) -> dict:
    """`{message id: [connection names]}` of the answers `user` may not see: in a chat that is
    not theirs, one that read a connection they may not use. Its author sees all of it."""
    if conversation.owner_id == user.id:
        return {}
    return connection_scope.hidden_by(user, messages)


def messages_of(conversation, user) -> ConversationMessagesResponse:
    qs = list(conversation.messages.order_by('timestamp').prefetch_related('attachments'))
    closed = hidden(user, conversation, qs)
    messages = [
        MessageOut(
            id=str(m.id),
            role=m.role,
            content='' if m.id in closed else m.content,
            hidden_by=closed.get(m.id, []),
            timestamp=m.timestamp.isoformat(),
            highlighted=m.highlighted,
            tokens_input=m.tokens_input,
            tokens_output=m.tokens_output,
            cost_usd=m.cost_usd,
            model_used=m.model_used,
            # R410: the account as it was written. NULL stays null — a row that never had
            # one must not gain an empty account, which the renderer reads as "consulted
            # none".
            sources=None if m.id in closed else m.sources,
            stopped=m.stopped,
            # Metadata only — the bytes are fetched per-attachment from `url`: the
            # same PATH the orchestrator emits, so one frontend drives both planes.
            # We add `?project_id=` because the serve route is project-scoped and the
            # frontend renders this string verbatim (<Image src>). The orchestrator
            # omits it while its own route requires it — that looks like a local bug,
            # not a shape we should copy.
            attachments=[]
            if m.id in closed
            else [AttachmentOut(**chat_output.reference(a)) for a in m.attachments.all()],
        )
        for m in qs
    ]
    total_input_tokens = sum(m.tokens_input or 0 for m in qs)
    total_output_tokens = sum(m.tokens_output or 0 for m in qs)
    total_tokens_used = total_input_tokens + total_output_tokens
    # The sum of the turns that carry a price; None when none does (a gateway's turns unless
    # the gateway reported what it billed), never a $0.00 nobody was charged.
    priced = [float(m.cost_usd) for m in qs if m.cost_usd is not None]
    total_cost_usd = sum(priced) if priced else None
    # backward compat: old conversations have compact_through/compact_summary but empty log
    log = [] if closed else conversation.compaction_log or []
    if not log and not closed and conversation.compact_through_id and conversation.compact_summary:
        log = [
            {
                'through_id': str(conversation.compact_through_id),
                'summary': conversation.compact_summary,
            }
        ]
    return ConversationMessagesResponse(
        compaction_log=[
            CompactionPoint(through_id=c['through_id'], summary=c['summary']) for c in log
        ],
        messages=messages,
        total_input_tokens=total_input_tokens,
        total_output_tokens=total_output_tokens,
        total_tokens_used=total_tokens_used,
        total_cost_usd=total_cost_usd,
        context=chat_context.transcript(conversation),
    )
