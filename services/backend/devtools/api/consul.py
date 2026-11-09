"""Dev Consul.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.

The council itself — roster, persona loading, vote prompts, synthesis prompt,
partial/total-loss handling — lives in `llm_core.consul` (the consul rung of
docs/private/ONE_MODEL_LAYER_PLAN.md). This module keeps what is genuinely this plane's:
auth, the one election of the vendor that answers (`utility_llm`: the conversation's own
vendor at its 'mid' tier, or the project default), and the SSE shell.
"""

import json

from django.db import connections
from django.http import HttpResponse, StreamingHttpResponse
from ninja.errors import HttpError

from llm_core import consul

from .. import api, conversation_access, file_utils, utility_llm
from ..models import DevToolsMessage
from ..schemas import DevConsulRequest

router = api.router


# ── Dev Consul ─────────────────────────────────────────────────────────────────


_CONSUL_SURFACE = 'consul'


@router.post('/chat/dev-consul/')
def dev_consul(request, data: DevConsulRequest, project_id: int):
    """Run dev consul: each agent persona weighs in, then stream a markdown synthesis."""
    if not request.user.is_authenticated:
        return HttpResponse(status=401)

    project = api.get_project_or_404(request, project_id)
    conversation = conversation_access.conversation_or_404(
        request.user, data.conversation_id, project=project, write=True
    )
    ask = utility_llm.asker(
        project, utility_llm.model_at(project, 'mid', conversation.model), _CONSUL_SURFACE
    )

    db_messages = list(
        DevToolsMessage.objects.filter(conversation=conversation).order_by('timestamp')
    )

    if data.decision_statement:
        decision = data.decision_statement
    else:
        user_msgs = [m for m in db_messages if m.role == DevToolsMessage.Role.USER]
        if not user_msgs:
            raise HttpError(
                400, 'No decision_statement provided and no user messages in conversation'
            )
        decision = user_msgs[-1].content

    context = consul.bounded_context((m.role, m.content) for m in db_messages)
    conv_id = data.conversation_id

    # Resolved BEFORE the stream opens, like the key below it: losing ONE voice is a
    # degraded council and still worth having; losing all six is not a council at all,
    # and `convene` refuses before anything is spent (llm_core.consul docstring).
    try:
        seated, no_brief = consul.convene(file_utils.get_agents_dir())
    except consul.CouncilCannotConvene as exc:
        api.logger.error(
            'dev_consul: no persona definition for %s under %s (conversation %s)',
            ', '.join(exc.absent),
            file_utils.get_agents_dir(),
            conv_id,
        )
        raise HttpError(503, str(exc))
    if no_brief:
        api.logger.error(
            'dev_consul: no persona definition for %s under %s (conversation %s)',
            ', '.join(no_brief),
            file_utils.get_agents_dir(),
            conv_id,
        )

    def vote(system: str, prompt: str) -> str:
        # Runs on a council pool thread: the connection Django opened for it is its own,
        # and nobody else will ever close it.
        try:
            return ask(system, prompt, 1024).text.strip()
        finally:
            connections.close_all()

    def generate():
        # Phase 1 — every seated persona votes independently, in parallel (core-owned)
        votes, no_answer = consul.run_votes(seated, decision, context, vote)

        if not votes:
            yield f'data: {json.dumps({"type": "error", "message": "All personas failed"})}\n\n'
            return

        # Phase 2 — stream synthesis as markdown in the council format
        if no_brief or no_answer:
            notice = consul.absence_notice(no_brief, no_answer, len(votes))
            yield f'data: {json.dumps({"type": "text", "content": notice})}\n\n'

        try:
            result = ask(consul.SYNTHESIS_SYSTEM, consul.synthesis_prompt(decision, votes), 4096)
        except HttpError as exc:
            api.logger.error('dev_consul: synthesis refused for conversation %s: %s', conv_id, exc)
            yield f'data: {json.dumps({"type": "error", "message": str(exc.message)})}\n\n'
            return
        except Exception:
            api.logger.exception('dev_consul: synthesis failed for conversation %s', conv_id)
            yield f'data: {json.dumps({"type": "error", "message": "Synthesis failed"})}\n\n'
            return
        yield f'data: {json.dumps({"type": "text", "content": result.text})}\n\n'
        yield f'data: {json.dumps({"type": "done"})}\n\n'

    response = StreamingHttpResponse(generate(), content_type='text/event-stream')
    response['X-Accel-Buffering'] = 'no'
    response['Cache-Control'] = 'no-cache'
    return response
