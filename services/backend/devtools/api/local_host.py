"""The box agent's token for "This computer", for the desktop app that starts the agent.

    POST /api/devtools/host/local-box/          header `X-Varic-Host-Token`, {live: [box_id]}
      -> [{box_id, token}]

Makes a "This computer" box for any workspace without one, then mints a NEW token for each
box not in `live` and ends what its last agent held (`local_box.mint_local_token`). `live` is
the boxes whose agent the app has running: they keep their token. The token exists in clear
in that one response and in the agent's environment.

Opened by the token the app started the server with (`auth.require_host_token`, the gate
`local-session` uses), because the app asks before anybody is signed in. Registered only
where that token exists; on hosted there is no such path. Not a box route (`host.py`):
nothing here is a `WorkerHost` credential.
"""

from django.conf import settings
from django.http import HttpResponse

from .. import api, local_box
from ..models import WorkerHost, Workspace
from ..schemas import LocalBoxAsk, LocalBoxRow
from .auth import require_host_token

router = api.router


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
