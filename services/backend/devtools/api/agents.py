import json
import time

from django.db import transaction
from django.http import JsonResponse, StreamingHttpResponse
from ninja import Body, Router
from ninja.errors import HttpError

from agents_core import triggers as shared_triggers

from .. import (
    agents,
    agents_browser,
    agents_chats,
    agents_inbox,
    agents_inbox_keys,
    agents_login,
    agents_memory,
    agents_router,
    agents_sources,
    agents_triggers,
    execution,
)
from .. import workspace_keys as ws_keys
from ..models import AgentEvent, AgentTurn
from . import devtools_auth, get_project_or_404

router = Router(auth=devtools_auth)

TICK_S, HEARTBEAT_S = 0.5, 15
#: How long one stream may hold a server worker (gunicorn runs a few sync ones). Past it the
#: stream closes and the page polls the turn instead (agentsStream.ts falls back by itself).
STREAM_S = 20
BOX_CHECKS = "The project's worker checks this when a turn starts."
SANDBOX = {'runtime': 'box', 'ready': None, 'message': BOX_CHECKS, 'image': None, 'building': False,
           'error': '', 'declined': False, 'download_mb': 0, 'disk_mb': 0}  # fmt: skip


def call(fn, *args, **kwargs):
    """`fn`, its failures as statuses. A Slack refusal keeps its parts (which to fix)."""
    from agentbuilder.slack_team import Refused

    try:
        return fn(*args, **kwargs)
    except Refused as exc:
        return JsonResponse(exc.body(), status=400)
    except agents.Conflict as exc:
        raise HttpError(409, str(exc)) from None
    except PermissionError as exc:
        raise HttpError(403, str(exc)) from None
    except LookupError as exc:
        raise HttpError(404, str(exc)) from None
    except ValueError as exc:
        raise HttpError(400, str(exc)) from None


def _agent(request, agent_id):
    found = agents.visible(request.user).select_related('project').filter(pk=agent_id).first()
    if found is None:
        raise HttpError(404, 'The requested agent does not exist.')
    return found


def _turn(request, turn_id):
    found = (AgentTurn.objects.select_related('agent__project', 'work')
             .filter(pk=turn_id, agent__in=agents.visible(request.user)).first())  # fmt: skip
    if found is None:
        raise HttpError(404, 'The requested turn does not exist.')
    return found


def _here():
    from django.conf import settings

    if settings.BOX_RPC_TRANSPORT == 'inproc':
        from .. import agents_here

        return agents_here
    return None


@router.get('/health/')
def health(request):
    """Harnesses and the sandbox are the box's, and hosted cannot see them: `installed`, `ready`
    and `image` are unknown (None), never a claim. A box that cannot run a turn says so on it."""
    if here := _here():
        return here.health()
    unknown = {'installed': None, 'version': None, 'bin': None, 'message': BOX_CHECKS}
    return {**unknown, 'harnesses': dict.fromkeys(('claude', 'codex', 'pi'), unknown),
            'sandbox': SANDBOX}  # fmt: skip


@router.get('/sandbox/')
def sandbox(request):
    return here.status() if (here := _here()) else SANDBOX


@router.post('/sandbox/setup/')
def sandbox_setup(request):
    return call(here.setup) if (here := _here()) else SANDBOX


@router.post('/sandbox/decline/')
def sandbox_decline(request):
    return here.decline() if (here := _here()) else SANDBOX


def _workspace(request, workspace_id=None):
    from .projects import _active_workspace_or_403

    return _active_workspace_or_403(request, workspace_id)


def place(request, project_id, workspace_id):
    """(workspace, project) of an agent being made: the project's, else `workspace_id`, else
    the active workspace with no project."""
    for key, value in (('project_id', project_id), ('workspace_id', workspace_id)):
        if value is not None and type(value) is not int:
            raise HttpError(400, f'The {key} must be a whole number.')
    if project_id is None:
        return _workspace(request, workspace_id), None
    project = get_project_or_404(request, project_id)
    if workspace_id not in (None, project.workspace_id):
        raise HttpError(400, 'That project is in another workspace.')
    return project.workspace, project


def _ctx(request, project_id, workspace_id, box_id):
    """Where an agent being made would run: its project, else its workspace on `box_id`."""
    if project_id is not None:
        return execution.of_project(get_project_or_404(request, project_id))
    workspace = _workspace(request, workspace_id)
    box = workspace.boxes.filter(pk=box_id).first() if box_id is not None else None
    return execution.of_workspace(workspace, box)


@router.get('/sources/')
def sources(request, project_id: int | None = None, workspace_id: int | None = None):
    """The connected sources an agent there may tick on its Sources card."""
    workspace, project = place(request, project_id, workspace_id)
    return agents_sources.rows(project, workspace)


@router.get('/providers/')
def providers(request, project_id: int | None = None, workspace_id: int | None = None,
              box_id: int | None = None):  # fmt: skip
    return agents_login.offered(_ctx(request, project_id, workspace_id, box_id))


@router.get('/workspace-keys/')
def workspace_keys(request, project_id: int):
    """The model keys saved for this project's workspace: names only."""
    project = get_project_or_404(request, project_id)
    return ws_keys.out(request.user, project.workspace)


@router.put('/workspace-keys/')
def save_workspace_key(request, project_id: int, data: dict = Body(...)):
    ws = get_project_or_404(request, project_id).workspace
    return call(ws_keys.save, request.user, ws, data.get('provider'), data.get('key'))


@router.delete('/workspace-keys/{provider}/')
def remove_workspace_key(request, provider: str, project_id: int):
    ws = get_project_or_404(request, project_id).workspace
    return call(ws_keys.remove, request.user, ws, provider)


@router.post('/approvals/{approval_id}/')
def answer_approval(request, approval_id: str, data: dict = Body(...)):
    call(agents.answer, request.user, approval_id, data.get('decision'), bool(data.get('always')))
    return {'answered': True}


@router.get('/triggers/')
def triggers(request):
    return [agents_triggers.out(t) for t in agents_triggers.visible(request.user)]


@router.get('/triggers/fires/')
def trigger_fires(request, limit: int = 20):
    return agents_triggers.fires(request.user, min(max(limit, 1), 200))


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
        payload, template = (data or {}).get('payload') or {}, t.config.get('prompt', '')
        if not template.strip() and t.config.get('github'):
            template = shared_triggers.github_run(t.config['github'], payload)[1]
        prompt = shared_triggers.render(template, payload)
    turn = call(agents_triggers.fire, t, prompt, 'test')
    return {'turn_id': turn and turn.id}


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


@router.post('/chatgpt/login/')
def chatgpt_login(request, project_id: int):
    """Start a ChatGPT sign-in for this project's agents: {login_id, url, code}."""
    from .. import agents_chatgpt, api

    return call(agents_chatgpt.start, api.get_owned_project_or_404(request, project_id))


@router.get('/chatgpt/login/{login_id}/')
def chatgpt_login_status(request, project_id: int, login_id: str):
    """{state: pending | done | failed | expired, account?, error?}."""
    from .. import agents_chatgpt
    from ..harness.autopick import after_connect

    project = get_project_or_404(request, project_id)
    state = agents_chatgpt.status(project, login_id)
    if state.get('state') == 'done':
        after_connect(request, 'chatgpt', project=project)
    return state


@router.delete('/chatgpt/')
def chatgpt_sign_out(request, project_id: int):
    from .. import agents_chatgpt, api

    agents_chatgpt.sign_out(api.get_owned_project_or_404(request, project_id))
    return {'signed_out': True}


@router.post('/triggers/router/try/')
def try_router(request, data: dict = Body(...)):
    """Classify a sample message with a router config, without running anything."""
    if type(data.get('agent_id')) is not int:
        raise HttpError(400, 'Choose an agent.')
    agent = _agent(request, data['agent_id'])
    config = data.get('config') or {}
    call(shared_triggers.check_routes, config)
    return call(agents_router.classify, agent, config, str(data.get('message') or ''))


@router.get('/turns/{turn_id}/')
def get_turn(request, turn_id: int):
    return agents.turn_out(_turn(request, turn_id))


@router.get('/turns/{turn_id}/steps/')
def turn_steps(request, turn_id: int, after: int = 0):
    return agents.steps(_turn(request, turn_id), after)


@router.get('/turns/{turn_id}/stream/')
def turn_stream(request, turn_id: int, after: int = 0):
    """Server-sent events, as the desktop sends them: new steps, the text being written, and
    `done` with the settled turn. Held at most STREAM_S; then the page polls."""
    turn = _turn(request, turn_id)

    def events(after=after):
        live, quiet, end = None, 0.0, time.monotonic() + STREAM_S
        while time.monotonic() < end:
            fresh = AgentTurn.objects.get(pk=turn.pk)
            page = agents.steps(fresh, after)
            if page['steps']:
                after = page['steps'][-1]['seq']
                yield f'event: steps\ndata: {json.dumps(page)}\n\n'
                quiet = 0.0
            if fresh.live != live:
                live = fresh.live
                yield f'event: live\ndata: {json.dumps({"text": live})}\n\n'
            if fresh.status not in agents.ACTIVE:
                yield f'event: done\ndata: {json.dumps(agents.turn_out(fresh))}\n\n'
                return
            quiet += TICK_S
            if quiet >= HEARTBEAT_S:
                yield ': still here\n\n'
                quiet = 0.0
            time.sleep(TICK_S)

    response = StreamingHttpResponse(events(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response


@router.post('/turns/{turn_id}/cancel/')
def cancel_turn(request, turn_id: int):
    turn = _turn(request, turn_id)
    agents.cancel(turn)
    return agents.turn_out(AgentTurn.objects.get(pk=turn.pk))


@router.post('/turns/{turn_id}/retry/')
def retry_turn(request, turn_id: int):
    return _sent(call(agents.retry, _turn(request, turn_id)))


@router.post('/turns/{turn_id}/steer/')
def steer_turn(request, turn_id: int, data: dict = Body(...)):
    return call(agents.steer, _turn(request, turn_id), str(data.get('message') or ''))


@router.get('/')
def list_agents(request, workspace_id: int | None = None):
    if here := _here():
        here.ensure_general(request.user)
    found = agents.visible(request.user)
    if workspace_id is not None:
        found = found.filter(workspace_id=workspace_id)
    return [agents.agent_out(a) for a in found]


@router.post('/')
def create_agent(request, data: dict = Body(...)):
    """An agent in a workspace (`workspace_id`, else the active one) that works on a project
    (`project_id`) or on none."""
    workspace, project = place(request, data.get('project_id'), data.get('workspace_id'))
    agent = call(agents.create, request.user, workspace, data, project=project)
    return agents.agent_out(agent)


@router.get('/{int:agent_id}/')
def get_agent(request, agent_id: int):
    return agents.agent_out(_agent(request, agent_id))


@router.get('/{agent_id}/browser/')
def browser_status(request, agent_id: int):
    return agents_browser.status(_agent(request, agent_id))


@router.get('/{agent_id}/issues/')
def issue_tools(request, agent_id: int):
    """{issues, pull_requests}: whether the workspace can give it each of its issue tools."""
    from .. import agents_issues

    return agents_issues.capable(_agent(request, agent_id))


@router.get('/{agent_id}/memory/')
def get_memory(request, agent_id: int):
    """Varic's copy of the agent's memory folder: notes, people and skills."""
    return agents_memory.view(_agent(request, agent_id))


@router.put('/{agent_id}/memory/')
def edit_memory(request, agent_id: int, data: dict = Body(...)):
    """{path, text}: write one file (text null removes it). The box takes it before the next turn."""
    return call(agents_memory.edit, _agent(request, agent_id), data.get('path'), data.get('text'))


@router.post('/{agent_id}/memory/pending/{pid}/')
def settle_memory(request, agent_id: int, pid: int, data: dict = Body(...)):
    """{approve: bool}: make or drop a change a memory review asked for."""
    return call(agents_memory.settle, _agent(request, agent_id), pid, data.get('approve') is True)


@router.post('/{agent_id}/learn/')
def learn(request, agent_id: int, data: dict = Body(...)):
    """{what}: a chat in which the agent learns it and writes it down as a skill."""
    e = call(agents_memory.learn, _agent(request, agent_id), data.get('what'), request.user)
    return {'turn_id': e.turn_id, 'session': e.session}


@router.patch('/{int:agent_id}/')
def update_agent(request, agent_id: int, data: dict = Body(...)):
    """A changed `project_id` moves an agent nothing has used yet (`agents.move_untouched`);
    the rest is saved as it is. Both or neither: a failing rest leaves it where it was."""
    agent = _agent(request, agent_id)
    with transaction.atomic():
        if 'project_id' in data and data['project_id'] != agent.project_id:
            _, project = place(request, data['project_id'], agent.workspace_id)
            call(agents.move_untouched, agent, project)
        return agents.agent_out(call(agents.update, agent, data))


@router.delete('/{int:agent_id}/')
def delete_agent(request, agent_id: int):
    """-> {kept: [{path, branch}]}: on this computer, the worktrees with work in them, left in the
    person's repo. On a box an agent's folder is its own clone, so nothing is kept to point at."""
    agent = _agent(request, agent_id)
    project, sandbox = agent.project, agent.sandbox
    call(agents.delete, agent)
    here = _here()
    return {'kept': here.sweep(project, agent_id, sandbox) if here else []}


@router.get('/{agent_id}/sessions/')
def list_sessions(request, agent_id: int, q: str = ''):
    return agents_chats.sessions(_agent(request, agent_id), q)


@router.patch('/{agent_id}/sessions/{session}/')
def rename_chat(request, agent_id: int, session: int, data: dict = Body(...)):
    return call(agents.rename, _agent(request, agent_id), session, data.get('title'))


@router.delete('/{agent_id}/sessions/{session}/', response={204: None})
def delete_chat(request, agent_id: int, session: int):
    call(agents.delete_chat, _agent(request, agent_id), session)
    return 204, None


@router.get('/{agent_id}/turns/')
def list_turns(request, agent_id: int, session: int | None = None, limit: int | None = None,
               before: int | None = None):  # fmt: skip
    """Newest first. `limit` pages it, `before` (a turn id) asks for the turns older than that one."""
    turns = _agent(request, agent_id).turns.select_related('work').prefetch_related('events').order_by('-id')  # fmt: skip
    if session is not None:
        turns = turns.filter(session=session)
    if before is not None:
        turns = turns.filter(id__lt=before)
    if limit is not None:
        turns = turns[: min(max(limit, 1), 200)]
    return [agents.turn_out(t) for t in turns]


def _sent(e) -> dict:
    """`turn_id` is null while the message waits behind its chat's run (GET .../events/)."""
    return {'turn_id': e.turn_id, 'event_id': e.id, 'session': e.session,
            'queued': e.turn_id is None or agents.waits(e.turn)}  # fmt: skip


@router.post('/{agent_id}/turns/')
def send_message(request, agent_id: int, data: dict = Body(...)):
    agent = _agent(request, agent_id)
    key = agents_inbox_keys.app(agent.pk, request.headers.get('Idempotency-Key', ''))
    return _sent(call(agents_inbox.post, AgentEvent.Source.APP, key=key, agent=agent,
                      session=data.get('session'), text=data.get('prompt'), by=request.user,
                      settings=data.get('settings'), payload=_zone(data)))  # fmt: skip


def _zone(data) -> dict:
    """The sender's IANA zone, so the agent is told their local time."""
    tz = data.get('tz')
    return {'tz': tz} if isinstance(tz, str) and 0 < len(tz) <= 64 else {}


@router.get('/{agent_id}/events/')
def waiting_events(request, agent_id: int, session: int):
    """The chat's messages that wait for its run to end."""
    return [agents.event_out(e) for e in agents_inbox.waiting(_agent(request, agent_id), session)]


@router.delete('/events/{event_id}/', response={204: None})
def cancel_event(request, event_id: int):
    """Take back a message that still waits."""
    found = AgentEvent.objects.filter(pk=event_id, agent__in=agents.visible(request.user)).first()
    if found is None:
        raise HttpError(404, 'That message does not exist.')
    call(agents_inbox.cancel, found)
    return 204, None
