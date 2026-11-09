"""Direct message create and highlight toggle.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from .. import api, conversation_access
from ..models import DevToolsMessage
from ..schemas import CreateMessageOut, CreateMessageRequest, MessageHighlightOut

router = api.router


@router.post('/chat/messages/', response=CreateMessageOut)
def create_message(request, data: CreateMessageRequest, project_id: int):
    project = api.get_project_or_404(request, project_id)
    conv = conversation_access.conversation_or_404(
        request.user, data.conversation_id, project=project, write=True
    )
    # Shipped-stream guard — a closed stream's conversations accept no new rows.
    api._assert_conversation_writable(conv)
    msg = DevToolsMessage.objects.create(
        conversation=conv,
        role=data.role,
        content=data.content,
    )
    return CreateMessageOut(id=str(msg.id), role=msg.role, content=msg.content)


@router.patch('/chat/messages/{message_id}/toggle-highlight/', response=MessageHighlightOut)
def toggle_message_highlight(request, message_id: str, project_id: int):
    project = api.get_project_or_404(request, project_id)
    try:
        msg = DevToolsMessage.objects.get(
            id=message_id, conversation__owner=request.user, conversation__project=project
        )
    except DevToolsMessage.DoesNotExist:
        raise HttpError(404, 'Message not found')
    msg.highlighted = not msg.highlighted
    msg.save(update_fields=['highlighted'])
    return MessageHighlightOut(
        id=str(msg.id),
        role=msg.role,
        content=msg.content,
        timestamp=msg.timestamp.isoformat(),
        highlighted=msg.highlighted,
        extracted_ticket_id=str(msg.extracted_ticket_id) if msg.extracted_ticket_id else None,
    )
