"""What the desktop app needs to start a runner for each project on this computer, and the
one box agent beside them.

    GET  /api/devtools/host/local-projects/     header `X-Varic-Host-Token`
      -> [{id, repo_path, runner_token}]
    POST /api/devtools/host/local-box/          header `X-Varic-Host-Token`
      -> [{box_id, token}]
    POST /api/devtools/host/team-pass/          header `X-Varic-Host-Token`
      {workspace, pass, reason} -> the `this-computer` status (never the pass) and `held`,
      the workspace this process showed before

`local-box` makes a "This computer" box for any workspace without one, then mints a NEW token
for each and ends what the last agent held (`local_box.mint_local_token`), so the app calls it
only when it has no live agent for that box. The token exists in clear in that one response and in the agent's environment.

The app supervises one runner per local project and starts each with the project's folder
and its runner token. It asks at launch and after it creates a project.

Opened by the token the app started the server with (`auth.require_host_token`, the same
gate as `local-session`), because the app asks before anybody is signed in and asks for
EVERY local project at once, with the folder each runs in. It is not a secret kept from the
signed-in session: `GET /runner-token/?project_id=` hands whoever can open a project its
runner token, as it does on hosted, and a page in the app's window is that person. What the
host token adds is the whole list in one unauthenticated-by-session call, not a stronger
wall around any one token. Registered only where that token exists; on hosted there is no
such path. Not a box route (`host.py`): nothing here is a `WorkerHost` credential.
"""

from django.conf import settings
from django.db.models import F
from django.http import HttpResponse
from ninja.errors import HttpError

from .. import agents_socket, api, local_box, team_link, this_computer
from ..models import RunnerToken, WorkerHost, WorkerHostProject, Workspace
from ..schemas import LocalBoxRow, LocalProjectRow
from ..schemas.host import TeamPushIn, TeamPushOut
from .auth import require_host_token
from .this_computer import status

router = api.router


def _local_projects(request):
    require_host_token(request)
    # `local_box.runs_here`, as one query: the project's box is the one marked
    # `this_computer`, and the edge between them carries the folder.
    edges = (
        WorkerHostProject.objects.filter(
            host__this_computer=True,
            project__box_id=F('host_id'),
            project__deleted_at__isnull=True,
        )
        .exclude(repo_path='')
        .order_by('project_id')
    )
    rows = []
    for edge in edges:
        token, _ = RunnerToken.objects.get_or_create(project_id=edge.project_id)
        rows.append(
            LocalProjectRow(id=edge.project_id, repo_path=edge.repo_path, runner_token=token.token)
        )
    return rows


def _local_box(request, response: HttpResponse):
    require_host_token(request)
    response['Cache-Control'] = 'no-store'
    # Every workspace has "This computer" from the app's first start, not from its first local
    # project: an agent with no project runs here (`execution`).
    for workspace_id in Workspace.objects.values_list('id', flat=True):
        local_box.this_computer(workspace_id)
    boxes = WorkerHost.objects.filter(this_computer=True, enabled=True).order_by('id')
    return [LocalBoxRow(box_id=box.id, token=local_box.mint_local_token(box)) for box in boxes]


def _team_pass(request, response: HttpResponse, data: TeamPushIn):
    """Hold the signed-in hosted workspaces, the active one, and each one's team pass
    (`team_link`). A workspace that no longer runs here has its agents stopped."""
    require_host_token(request)
    response['Cache-Control'] = 'no-store'
    links = [(data.workspace, data.team_pass), *((o.workspace, o.team_pass) for o in data.others)]
    if any(p is not None and (ws is None or p.workspace.id != ws.id) for ws, p in links):
        raise HttpError(400, 'The pass is for another workspace.')
    if data.workspace is None and data.others:
        raise HttpError(400, 'Name the active workspace.')
    others = [o.dict(by_alias=True) for o in data.others]
    before = team_link.current()
    dropped = team_link.push(
        data.workspace.dict() if data.workspace else None,
        data.team_pass.dict() if data.team_pass else None,
        data.reason,
        others,
    )
    if data.workspace is not None:
        this_computer.adopt_untagged(data.workspace.id)
    this_computer.stop({**this_computer.strays(), **dropped})
    agents_socket.wake()  # Slack listens for every signed-in workspace
    return {**status(), 'held': before.workspace_id if before else None}


if getattr(settings, 'VARIC_HOST_TOKEN', ''):
    router.post('/host/team-pass/', response=TeamPushOut, auth=None)(_team_pass)
    router.post('/host/local-box/', response=list[LocalBoxRow], auth=None)(_local_box)
    router.get('/host/local-projects/', response=list[LocalProjectRow], auth=None)(_local_projects)
