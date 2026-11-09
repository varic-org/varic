"""Stop a chat turn (POST /chat/stop/).

`router` IS api.py's router, so this route registers on import. See `devtools/chat_detach.py`
for what a stop is, which turns can be given one, and what a late one finds.
"""

from .. import api, chat_detach, conversation_access
from ..schemas import ChatStopOut, ChatStopRequest

router = api.router


@router.post('/chat/stop/', response=ChatStopOut)
def chat_stop(request, data: ChatStopRequest, project_id: int):
    """Stop the reply being written for a conversation of this project, or the turn sent
    with `turn_key`. Nothing running for it is an answer, not an error: the person pressed
    Stop as the reply ended. A key is only ever looked up among this user's own turns on
    this project, so an unknown one says nothing about anyone else's."""
    project = api.get_project_or_404(request, project_id)
    conversation = None
    if data.conversation_id is not None:
        conversation = conversation_access.conversation_or_404(
            request.user, data.conversation_id, project=project, write=True
        ).id
    key = (request.user.id, project.id, data.turn_key) if data.turn_key else None
    return {'stopped': chat_detach.stop(conversation, key)}
