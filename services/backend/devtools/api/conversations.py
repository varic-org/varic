"""Conversation list, patch, pin, delete and messages.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.db.models import Count, Exists, Max, OuterRef, Subquery
from django.db.models.functions import Coalesce, Substr
from django.utils import timezone
from ninja.errors import HttpError

from .. import (
    api,
    branch_claim,
    branch_naming,
    chat_context,
    chat_output,
    chat_sync,
    conversation_access,
    issue_keys,
)
from ..models import (
    DevToolsConversation,
    DevToolsMessage,
    DevToolsPlan,
    RunSession,
)
from ..schemas import (
    AttachmentOut,
    CompactionPoint,
    ConversationMessagesResponse,
    ConversationSummary,
    ConversationTitlePatch,
    MessageOut,
    PromoteStreamOut,
    PromoteStreamRequest,
)

router = api.router

# Both planes refuse a General promote with THESE WORDS — the twin convention. The orchestrator
# carries the same literal (`orchestrator/web_streams.py`); the planes cannot import each other,
# so the two copies are the contract and `test_promote_general_refused` (×2) is what holds them
# equal.
PROMOTE_GENERAL_REFUSED = (
    'General chat creates nothing — only a conversation that already belongs to a workstream '
    'can be forked into a new workstream.'
)


def _default_stream_name(conversation) -> str:
    """Stream name for a promote: the source conversation's title, else a default."""
    title = (getattr(conversation, 'title', '') or '').strip()
    return title[:200] if title else 'New workstream'


@router.post('/conversations/{conversation_id}/promote/', response=PromoteStreamOut)
def promote_conversation_to_stream(
    request, conversation_id: str, payload: PromoteStreamRequest, project_id: int
):
    """Fork a STREAM-SCOPED conversation into a new Stream: create the stream + a fresh
    stream-scoped conversation seeded with a summary of the source thread. The source conversation
    is left untouched. A General conversation (no stream) is REFUSED — General chat creates
    nothing. Nested under /conversations/{id}/ so the literal route can never be shadowed by
    the /streams/{stream_id}/ param route."""
    project = api.get_project_or_404(request, project_id)
    api._validate_id(conversation_id, 'conversation_id')
    source = conversation_access.conversation_or_404(
        request.user, conversation_id, project=project, write=True
    )
    if source.stream_id is None:
        raise HttpError(400, PROMOTE_GENERAL_REFUSED)

    name = (payload.name or '').strip() or _default_stream_name(source)
    target_branch = api._normalize_target_branch(project, payload.target_branch)
    work_branch = api._normalize_work_branch(project, payload.work_branch, target_branch)
    stream = RunSession.objects.create(
        owner=project.owner,
        project=project,
        name=name,
        auto_close=False,
        status=RunSession.Status.ACTIVE,
    )
    # FB-27/FB-30: promote-from-chat offers the same branch choice as the New-stream dialog —
    # two entry points that meant different things by the same words would be worse than neither.
    stream.user_owned_branch = bool(work_branch)
    stream.target_branch = target_branch  # FB-3: chosen at creation, then immutable
    branch_claim.store(
        stream,
        lambda: (
            work_branch
            or branch_naming.mint_branch(
                name,
                f's{stream.id}',
                f'runner/stream-{stream.id}',
                template=issue_keys.naming(project).branch_template,
                target=target_branch or project.default_branch,
                taken=lambda b: api._branch_taken(project, b),
            )
        ),
        fields=('target_branch', 'user_owned_branch'),
    )

    seed = DevToolsConversation.objects.create(
        owner=request.user,
        workspace=project.workspace,
        project=project,
        stream=stream,
        model=source.model,
        title=name,
        compact_summary=source.compact_summary or '',
    )
    source_msgs = source.messages.filter(role__in=['user', 'assistant']).order_by('timestamp')
    DevToolsMessage.objects.bulk_create(
        [
            DevToolsMessage(
                conversation=seed,
                role=msg.role,
                content=msg.content,
            )
            for msg in source_msgs
        ]
    )
    return PromoteStreamOut(stream=api._stream_to_out(stream), seed_conversation_id=str(seed.id))


def _listed(qs):
    """A list row's facts as annotations: one query for the whole list, never a transcript."""
    msgs = DevToolsMessage.objects.filter(conversation=OuterRef('pk'))

    def head(role, order, n):
        first = msgs.filter(role=role).order_by(order).annotate(head=Substr('content', 1, n))
        return Subquery(first.values('head')[:1])

    return qs.select_related('owner').annotate(
        latest_activity=Coalesce(Max('messages__timestamp'), 'created_at'),
        n_messages=Count('messages'),
        first_user=head('user', 'timestamp', 81),
        # Room for the snippet's leading whitespace, which is stripped before it is cut.
        last_agent=head('assistant', '-timestamp', 400),
        owes=Exists(msgs.filter(chat_sync.OWED)),
    )


def summary(conv, user) -> ConversationSummary:
    """One list row; a conversation not read through `_listed` is read again through it."""
    if not hasattr(conv, 'n_messages'):
        conv = _listed(DevToolsConversation.objects.filter(pk=conv.pk)).get()
    raw = conv.first_user or ''
    preview = (raw[:80] + '…') if len(raw) > 80 else raw or 'Empty conversation'
    # Home stream-card snippet: the LAST assistant message.
    agent_raw = (conv.last_agent or '').strip()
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
        cloud_id=str(conv.cloud_id) if conv.cloud_id else None,
        unsynced=conv.project_id is None
        and conv.cloud_workspace_id is not None
        and (not conv.synced or conv.owes),
    )


def list_rows(user, qs) -> list[ConversationSummary]:
    return [summary(conv, user) for conv in _listed(qs).order_by('-pinned', '-latest_activity')]


@router.get('/conversations/', response=list[ConversationSummary])
def list_conversations(request, project_id: int, stream_id: int | None = None):
    project = api.get_project_or_404(request, project_id)
    # Streams: scope to one stream's chats; no stream_id ⇒ General (unassigned, stream IS NULL).
    stream_filter = {'stream_id': stream_id} if stream_id else {'stream__isnull': True}
    return list_rows(
        request.user,
        conversation_access.listed(request.user, project=project).filter(**stream_filter),
    )


def patch_one(user, conv, data: ConversationTitlePatch) -> ConversationSummary:
    # ONLY WHAT THE BODY CARRIES. `model_fields_set` is what tells an omitted field from an
    # explicit null: the Sources picker PATCHes `sources` alone, and writing `title` from
    # its default would silently rename that conversation to ''.
    sent = data.model_fields_set
    if 'title' in sent and data.title is None:
        raise HttpError(400, 'title must not be null')
    fields = ['updated_at']
    if 'title' in sent:
        # A landing chat's hosted copy is behind on its title now (`chat_sync`).
        conv.title, conv.synced = data.title, False
        fields += ['title', 'synced']
    if 'sources' in sent:
        # NULL = never narrowed (every connection); a list = exactly those ids.
        conv.sources = data.sources
        fields.append('sources')
    conv.save(update_fields=fields)
    return summary(conv, user)


def pin_one(user, conv) -> ConversationSummary:
    conv.pinned, conv.synced = not conv.pinned, False
    conv.save(update_fields=['pinned', 'synced', 'updated_at'])
    return summary(conv, user)


def delete_one(conv):
    conv.is_deleted = True
    conv.deleted_at = timezone.now()
    # A landing chat hosted holds a copy of is kept until hosted is told (`chat_sync`).
    conv.pending_delete = conv.cloud_id is not None
    conv.save(update_fields=['is_deleted', 'deleted_at', 'pending_delete', 'updated_at'])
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
    return messages_of(_own(request, conversation_id, project_id, write=False))


def messages_of(conversation) -> ConversationMessagesResponse:
    qs = list(conversation.messages.order_by('timestamp').prefetch_related('attachments'))
    # ONE query for the whole transcript — see MessageOut.has_plan.
    planned = set(
        DevToolsPlan.objects.filter(conversation=conversation).values_list('message_id', flat=True)
    )
    messages = [
        MessageOut(
            id=str(m.id),
            role=m.role,
            content=m.content,
            timestamp=m.timestamp.isoformat(),
            highlighted=m.highlighted,
            extracted_ticket_id=str(m.extracted_ticket_id) if m.extracted_ticket_id else None,
            has_plan=str(m.id) in planned,
            tokens_input=m.tokens_input,
            tokens_output=m.tokens_output,
            cost_usd=m.cost_usd,
            model_used=m.model_used,
            # R410: the account as it was written. NULL stays null — a row that never had
            # one must not gain an empty account, which the renderer reads as "consulted
            # none".
            sources=m.sources,
            shape_miss=m.shape_miss,
            stopped=m.stopped,
            client_id=str(m.client_id) if m.client_id else None,
            # Metadata only — the bytes are fetched per-attachment from `url`: the
            # same PATH the orchestrator emits, so one frontend drives both planes.
            # We add `?project_id=` because the serve route is project-scoped and the
            # frontend renders this string verbatim (<Image src>). The orchestrator
            # omits it while its own route requires it — that looks like a local bug,
            # not a shape we should copy.
            attachments=[AttachmentOut(**chat_output.reference(a)) for a in m.attachments.all()],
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
    log = conversation.compaction_log or []
    if not log and conversation.compact_through_id and conversation.compact_summary:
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
