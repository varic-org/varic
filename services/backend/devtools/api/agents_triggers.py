"""The trigger routes under /api/agents/: a workspace's triggers and their fires, a webhook's
public URL, and trying a router config."""

from django.http import JsonResponse
from ninja import Body
from ninja.errors import HttpError

from agents_core import triggers as shared_triggers

from .. import agents, agents_router, agents_triggers
from .agents import _agent, _listed, call, router


@router.get('/triggers/')
def triggers(request, workspace_id: int | None = None):
    found = _listed(
        request, agents_triggers.visible(request.user), workspace_id, field='agent__workspace'
    )
    return [agents_triggers.out(t) for t in found]


@router.get('/triggers/fires/')
def trigger_fires(request, limit: int = 20, workspace_id: int | None = None):
    listed = _listed(request, agents.visible(request.user), workspace_id)
    return agents_triggers.fires(listed, min(max(limit, 1), 200))


@router.post('/triggers/')
def create_trigger(request, data: dict = Body(...)):
    return call(agents_triggers.create, request.user, data)


def _trigger(request, trigger_id):
    found = agents_triggers.visible(request.user).filter(pk=trigger_id).first()
    if found is None:
        raise HttpError(404, 'That trigger does not exist.')
    return found


@router.patch('/triggers/{trigger_id}/')
def update_trigger(request, trigger_id: int, data: dict = Body(...)):
    return call(agents_triggers.update, _trigger(request, trigger_id), data, request.user)


@router.delete('/triggers/{trigger_id}/', response={204: None})
def delete_trigger(request, trigger_id: int):
    from .. import agents_jobs

    t = _trigger(request, trigger_id)
    agents_jobs.cancel(t, 'from the Triggers page') if agents_jobs.is_job(t) else t.delete()
    return 204, None


@router.post('/triggers/{trigger_id}/url/')
def webhook_url(request, trigger_id: int):
    return call(agents_triggers.new_url, _trigger(request, trigger_id))


@router.post('/triggers/{trigger_id}/test/')
def test_trigger(request, trigger_id: int, data: dict = Body(default={})):
    """Fire it now; a webhook sends its template filled from `payload` (a sample body)."""
    t = _trigger(request, trigger_id)
    prompt = ''
    if t.kind == 'webhook':
        payload = (data or {}).get('payload') or {}
        prompt = shared_triggers.render(shared_triggers.template(t.config), payload)
    turn = call(agents_triggers.fire, t, prompt, 'test', request.user)
    return {'turn_id': turn and turn.id}


@router.post('/triggers/{trigger_id}/run/')
def run_trigger(request, trigger_id: int, data: dict = Body(default={})):
    """Start its run now, its prompt filled from `inputs` (field -> text)."""
    turn = call(
        agents_triggers.run_with,
        _trigger(request, trigger_id),
        (data or {}).get('inputs'),
        request.user,
    )
    return {'turn_id': turn.id}


@router.post('/hooks/{trigger_id}/{token}/', auth=None)
def webhook(request, trigger_id: int, token: str, wait: int = 0):
    """A webhook trigger's public URL: the JSON body fills its prompt and the agent starts a new
    chat on the project's box. `?wait=1` holds the call for the answer (up to two minutes)."""
    if len(request.body) > shared_triggers.MAX_BODY:
        return JsonResponse({'error': 'That body is too large.'}, status=413)
    status, answer = agents_triggers.receive(
        trigger_id, token, request.body.decode('utf-8', 'replace'), wait=bool(wait),
        delivery=agents_triggers.delivery(request.headers),
        event=request.headers.get(agents_triggers.EVENT_HEADER) or '',
    )  # fmt: skip
    return JsonResponse(answer, status=status)


@router.post('/triggers/router/try/')
def try_router(request, data: dict = Body(...)):
    """Classify a sample message with a router config, without running anything."""
    if type(data.get('agent_id')) is not int:
        raise HttpError(400, 'Choose an agent.')
    agent = _agent(request, data['agent_id'])
    config = data.get('config') or {}
    call(shared_triggers.check_routes, config)
    return call(agents_router.classify, agent, config, str(data.get('message') or ''))
