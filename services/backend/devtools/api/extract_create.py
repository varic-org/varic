"""Materialising an extracted ticket, and listing what was created.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from django.db import transaction
from ninja.errors import HttpError

from .. import api, conversation_access
from ..models import DevToolsExtractedTicket, DevToolsMessage
from ..schemas import (
    CreatedTicketOut,
    CreateTicketFromExtractedRequest,
    CreateTicketFromExtractedResponse,
)

router = api.router


@router.post('/chat/create-ticket/', response=CreateTicketFromExtractedResponse)
def create_ticket_from_extracted(request, form: CreateTicketFromExtractedRequest, project_id: int):
    """Convert a draft DevToolsExtractedTicket into a formal DevToolsTicket.

    Creates the ticket, marks the extracted draft as converted, and writes a
    read-only system message to the conversation recording the outcome.
    """
    project = api.get_project_or_404(request, project_id)

    # 1. Fetch extracted ticket — 404 if not found
    try:
        extracted = DevToolsExtractedTicket.objects.get(id=form.extracted_ticket_id)
    except (DevToolsExtractedTicket.DoesNotExist, Exception):
        raise HttpError(404, 'Extracted ticket not found')

    # 2. Fetch conversation — 404 if not owned by calling user or not in project
    conversation = conversation_access.conversation_or_404(
        request.user, form.conversation_id, project=project, write=True
    )
    # Shipped-stream guard (defense in depth — covers pre-existing drafts): converting a
    # draft onto a CLOSED stream would bind the ticket to a dead lane the claim path
    # (status=ACTIVE) never picks up. Block; do NOT fall back to General.
    api._assert_conversation_writable(conversation)

    # 3. Create the formal ticket atomically. The lane counter row the allocator locks
    #    serialises the id allocation (same pattern as create_ticket).
    with transaction.atomic():
        # Converting a draft is a write-path: its prereqs must be in the target lane
        # (the source conversation's stream) — same-lane invariant.
        api._assert_prereqs_same_lane(
            project,
            extracted.prerequisites or [],
            conversation.stream_id,
        )

        ticket = api._create_ticket_with_unique_id(
            project,
            # Streams: inherit the source conversation's stream (NULL = General).
            conversation.stream,
            agent=extracted.agent,
            type=extracted.type,
            status='ready',
            prerequisites=extracted.prerequisites or [],
            what_to_do=extracted.what_to_do,
            acceptance_criteria=extracted.acceptance_criteria or [],
            notes=extracted.notes or '',
            conversation_id=form.conversation_id,
        )

        # 4. Mark draft as converted and link actual ticket
        extracted.status = DevToolsExtractedTicket.Status.CONVERTED
        extracted.actual_ticket = ticket
        extracted.save(update_fields=['status', 'actual_ticket', 'updated_at'])

    # 5. Write read-only system message to the conversation
    content = (
        f'Ticket created: {ticket.id}\n'
        f'Agent: {ticket.agent}\n'
        f'Type: {ticket.type}\n'
        f'Status: {ticket.status}\n\n'
        f'[This message is read-only and was generated automatically.]'
    )
    msg = DevToolsMessage.objects.create(
        conversation=conversation,
        role=DevToolsMessage.Role.SYSTEM,
        content=content,
        extracted_ticket=extracted,
    )

    return CreateTicketFromExtractedResponse(
        ticket_id=ticket.id,
        message_id=str(msg.id),
    )


@router.get('/chat/{conversation_id}/created-tickets/', response=list[CreatedTicketOut])
def list_created_tickets(request, conversation_id: str, project_id: int):
    """Return all DevToolsExtractedTickets with status=converted for the given
    conversation, each paired with its actual_ticket fields. Used by the
    frontend on load to re-hydrate which tickets came from this chat."""
    project = api.get_project_or_404(request, project_id)
    qs = (
        DevToolsExtractedTicket.objects.filter(
            created_from_conversation_id=conversation_id,
            status=DevToolsExtractedTicket.Status.CONVERTED,
            actual_ticket__owner=project.owner,
            actual_ticket__project=project,
        )
        .exclude(actual_ticket__isnull=True)
        .select_related('actual_ticket')
        .order_by('created_at')
    )
    result = []
    for et in qs:
        ticket = et.actual_ticket
        result.append(
            CreatedTicketOut(
                id=ticket.id,
                extracted_id=str(et.id),
                title=et.title,
                agent=ticket.agent,
                type=ticket.type,
                status=ticket.status,
                created_at=et.created_at.isoformat(),
            )
        )
    return result
