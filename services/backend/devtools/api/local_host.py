"""What the desktop app needs to start a runner for each project on this computer, and the
one box agent beside them.

    GET  /api/devtools/host/local-projects/     header `X-Varic-Host-Token`
      -> [{id, repo_path, runner_token}]
    POST /api/devtools/host/local-box/          header `X-Varic-Host-Token`, {live: [box_id]}
      -> [{box_id, token}]

`local-box` makes a "This computer" box for any workspace without one, then mints a NEW token
for each box not in `live` and ends what its last agent held (`local_box.mint_local_token`).
`live` is the boxes whose agent the app has running: they keep their token. The token exists in clear in that one response and in the agent's environment.

The app supervises one runner per local project and starts each with the project's folder
and its runner token. It asks at launch and after it creates a project or a
workspace.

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

from .. import api, local_box
from ..models import RunnerToken, WorkerHost, WorkerHostProject, Workspace
from ..schemas import LocalBoxAsk, LocalBoxRow, LocalProjectRow
from .auth import require_host_token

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


def _local_box(request, response: HttpResponse, data: LocalBoxAsk):
    require_host_token(request)
    response['Cache-Control'] = 'no-store'
    # Every workspace has "This computer" from the app's first start, not from its first local
    # project: an agent with no project runs here (`execution`).
    for workspace_id in Workspace.objects.values_list('id', flat=True):
        local_box.this_computer(workspace_id)
    boxes = WorkerHost.objects.filter(this_computer=True, enabled=True)
    boxes = boxes.exclude(pk__in=data.live).order_by('id')
    return [LocalBoxRow(box_id=box.id, token=local_box.mint_local_token(box)) for box in boxes]


if getattr(settings, 'VARIC_HOST_TOKEN', ''):
    router.post('/host/local-box/', response=list[LocalBoxRow], auth=None)(_local_box)
    router.get('/host/local-projects/', response=list[LocalProjectRow], auth=None)(_local_projects)
