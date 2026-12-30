from django.db import transaction
from django.http import JsonResponse
from ninja import Body, Router
from ninja.errors import HttpError

from .. import (
    agent_usage,
    agents,
    agents_browser,
    agents_inbox,
    agents_inbox_keys,
    agents_login,
    agents_memory,
    agents_seen,
    agents_sources,
    execution,
    workstream_chat,
)
from .. import workspace_keys as ws_keys
from ..extension import agent as extension_agent
from ..models import Agent, AgentEvent, AgentTurn, WorkspaceMembership
from . import devtools_auth, get_project_or_404

router = Router(auth=devtools_auth)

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


def _out(request, agent, seen=None) -> dict:
    """The agent as this person is sent it: its sources whole (`agents_sources.shown`), its last
    turn as they may see it, and whose access a run nobody asks for uses (`built_by`)."""
    seen = {} if seen is None else seen
    sources = agents_sources.shown(agent, request.user, seen)
    out = agents_seen.agent(request.user, agent, agents.agent_out(agent))
    return {**out, 'sources': sources, 'built_by': _built_by(agent, seen)}


def _built_by(agent, seen) -> str:
    """Its builder's name while they are an active member of its workspace (`seen` holds each
    workspace's, read once), else ''."""
    key = ('active', agent.workspace_id)
    if key not in seen:
        seen[key] = set(WorkspaceMembership.objects.filter(
            workspace_id=agent.workspace_id, status=WorkspaceMembership.Status.ACTIVE,
            user__is_active=True,
        ).values_list('user_id', flat=True))  # fmt: skip
    u = agent.created_by
    return (u.get_full_name() or u.username) if u and u.pk in seen[key] else ''


def turn_or_404(request, turn_id):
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


def _listed(request, rows, workspace_id=None, field='workspace'):
    """`rows` of a list's workspace: the one named (a member's alone), else the active one;
    none when the caller is in no workspace."""
    from .. import api

    ws = workspace_id if workspace_id is not None else api.active_workspace(request)
    return rows.none() if ws is None else rows.filter(**{field: ws})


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
def sources(request, project_id: int | None = None, workspace_id: int | None = None,
            agent_id: int | None = None):  # fmt: skip
    """The connected sources an agent there shows on its Sources card, as this person may tick
    them. `agent_id`: that agent's card; it must be one they may open."""
    workspace, project = place(request, project_id, workspace_id)
    if agent_id is not None:
        _agent(request, agent_id)
    return agents_sources.rows(project, workspace, request.user)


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


@router.post('/chatgpt/login/')
def chatgpt_login(request, project_id: int):
    """Start a ChatGPT sign-in for this project's agents: {login_id, url, code}."""
    from .. import agents_chatgpt, api

    return call(agents_chatgpt.start, api.get_owned_project_or_404(request, project_id))


@router.get('/chatgpt/login/{login_id}/')
def chatgpt_login_status(request, project_id: int, login_id: str):
    """{state: pending | done | failed | expired, account?, error?}."""
    from .. import agents_chatgpt
    from ..first_model import after_connect

    project = get_project_or_404(request, project_id)
    state = agents_chatgpt.status(project, login_id)
    if state.get('state') == 'done':
        after_connect('chatgpt', project=project)
    return state


@router.delete('/chatgpt/')
def chatgpt_sign_out(request, project_id: int):
    from .. import agents_chatgpt, api

    agents_chatgpt.sign_out(api.get_owned_project_or_404(request, project_id))
    return {'signed_out': True}


@router.get('/{agent_id}/sessions/{session}/changes/')
def chat_changes(request, agent_id: int, session: int, path: str = ''):
    """All a chat-built workstream changed so far: {before, after, files, additions, deletions},
    and with `path` that file's {patch, cut}."""
    return call(workstream_chat.all_changes, _agent(request, agent_id), session, path)


@router.post('/{agent_id}/sessions/{session}/ship/', response={202: dict})
def ship_chat(request, agent_id: int, session: int):
    """Ask the project's box to ship a chat-built workstream: push its branch and open its pull
    request, or with no GitHub move the branch in the folder. The stream's `build.busy` is
    'ship' until it has; then `build.shipped`, or `build.error` says why not."""
    call(workstream_chat.ship, _agent(request, agent_id), session)
    return 202, {'queued': True}


@router.get('/')
def list_agents(request, workspace_id: int | None = None):
    found = _listed(request, agents.visible(request.user), workspace_id)
    found = agents_seen.with_last_used(found.select_related('project', 'workspace', 'created_by'))
    seen = {}
    return [_out(request, a, seen) for a in found.exclude(template=workstream_chat.TEMPLATE)]


@router.post('/')
def create_agent(request, data: dict = Body(...)):
    """An agent in a workspace (`workspace_id`, else the active one) that works on a project
    (`project_id`) or on none."""
    workspace, project = place(request, data.get('project_id'), data.get('workspace_id'))
    agent = call(agents.create, request.user, workspace, data, project=project)
    return _out(request, agent)


@router.get('/{int:agent_id}/')
def get_agent(request, agent_id: int):
    return _out(request, _agent(request, agent_id))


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
    if why := workstream_chat.fixed(agent, data) or extension_agent.kept(agent, data):
        raise HttpError(400, why)
    with transaction.atomic():
        if 'sources' in data:  # read under its row lock, so an untick at the same time stands
            locked = Agent.objects.select_for_update().filter(pk=agent.pk)
            agent.sources = locked.values_list('sources', flat=True).get()
        if 'project_id' in data and data['project_id'] != agent.project_id:
            _, project = place(request, data['project_id'], agent.workspace_id)
            call(agents.move_untouched, agent, project)
        return _out(request, call(agents.update, agent, data, request.user))


@router.delete('/{int:agent_id}/')
def delete_agent(request, agent_id: int):
    """-> {kept: [{path, branch}]}: on this computer, the worktrees with work in them, left in the
    person's repo. On a box an agent's folder is its own clone, so nothing is kept to point at."""
    agent = _agent(request, agent_id)
    if why := workstream_chat.fixed(agent) or extension_agent.kept(agent):
        raise HttpError(400, why)
    project, sandbox = agent.project, agent.sandbox
    call(agents.delete, agent)
    here = _here()
    return {'kept': here.sweep(project, agent_id, sandbox) if here else []}


@router.get('/{agent_id}/sessions/')
def list_sessions(request, agent_id: int, q: str = ''):
    return agents_seen.sessions(request.user, _agent(request, agent_id), q)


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
    agent = _agent(request, agent_id)
    turns = agent.turns.select_related('work').prefetch_related('events').order_by('-id')
    if session is not None:
        turns = turns.filter(session=session)
    if before is not None:
        turns = turns.filter(id__lt=before)
    if limit is not None:
        turns = turns[: min(max(limit, 1), 200)]
    return agent_usage.with_builds(agents_seen.turns(request.user, agent, turns))


def sent_out(e) -> dict:
    """`turn_id` is null while the message waits behind its chat's run (GET .../events/)."""
    return {'turn_id': e.turn_id, 'event_id': e.id, 'session': e.session,
            'queued': e.turn_id is None or agents.waits(e.turn)}  # fmt: skip


@router.post('/{agent_id}/turns/')
def send_message(request, agent_id: int, data: dict = Body(...)):
    agent = _agent(request, agent_id)
    key = agents_inbox_keys.app(agent.pk, request.headers.get('Idempotency-Key', ''))
    return sent_out(call(agents_inbox.post, AgentEvent.Source.APP, key=key, agent=agent,
                      session=data.get('session'), text=data.get('prompt'), by=request.user,
                      settings=data.get('settings'), payload=_zone(data),
                      **({'approvals': data['approvals']} if data.get('approvals') else {})))  # fmt: skip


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
