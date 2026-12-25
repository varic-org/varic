"""The Teams connection's routes under /api/agents/: the messaging endpoint Teams posts to, and
what the Teams card in Integrations calls -- status, connect, the app package to upload."""

import json
import logging

from django.http import HttpResponse, JsonResponse
from ninja.errors import HttpError

from .. import agents_teams, agents_teams_in, teams_auth, teams_manifest, teams_setup, teams_status
from ..schemas import TeamsConnectRequest
from . import get_project_or_404
from .agents import _workspace, router

log = logging.getLogger(__name__)

MAX_BODY = 256 * 1024


def _scope(request, project_id, workspace_id):
    if project_id is not None:
        return get_project_or_404(request, project_id), None
    return None, _workspace(request, workspace_id)


@router.post('/teams/messages/', auth=None)
def teams_messages(request):
    """Bot Framework delivers here. Only a request Microsoft signed for a bot and tenant this
    server holds is taken; it is acked at once and handled by the inbox."""
    if len(request.body) > MAX_BODY:
        return JsonResponse({'error': 'That body is too large.'}, status=413)
    try:
        activity = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'error': 'Not JSON.'}, status=400)
    if not isinstance(activity, dict):
        return JsonResponse({'error': 'Not an activity.'}, status=400)
    try:
        claims = teams_auth.claims(request.headers.get('Authorization') or '', activity)
    except teams_auth.Refused as exc:
        log.warning('Teams request refused: %s', exc)
        return JsonResponse({'error': 'Unauthorized.'}, status=401)
    conn = agents_teams.for_app(str(claims.get('aud') or ''))
    tenant = ((activity.get('channelData') or {}).get('tenant') or {}).get('id')
    if conn is None or tenant != (conn.public_config or {}).get('tenant_id'):
        return JsonResponse({'error': 'Not found.'}, status=404)
    agents_teams_in.inbound(conn, activity)
    return HttpResponse(status=200)


@router.get('/teams/')
def teams(request, project_id: int | None = None, workspace_id: int | None = None,
          channels: bool = False):  # fmt: skip
    """The connection's state; with `channels`, each team's channels for the trigger picker."""
    project, workspace = _scope(request, project_id, workspace_id)
    return teams_status.status(project, workspace, channels)


@router.put('/teams/')
def connect_teams(request, data: TeamsConnectRequest, project_id: int | None = None,
                  workspace_id: int | None = None):  # fmt: skip
    """Connect the workspace's own Teams bot. A refusal names the field to fix: {detail, code,
    microsoft}."""
    project, workspace = _scope(request, project_id, workspace_id)
    try:
        return teams_setup.save(project, request.user, data.app_id.strip(),
                                data.tenant_id.strip(), data.secret.strip(), workspace)  # fmt: skip
    except teams_setup.Refused as exc:
        return JsonResponse(exc.body(), status=400)


@router.get('/teams/manifest/')
def teams_manifest_zip(request, project_id: int | None = None, workspace_id: int | None = None):
    """The Teams app package (zip) for the workspace's connected bot."""
    project, workspace = _scope(request, project_id, workspace_id)
    conn = teams_setup.row(workspace if workspace is not None else project.workspace)
    app_id = (conn.public_config or {}).get('app_id') if conn else ''
    if not app_id:
        raise HttpError(404, 'Connect Teams first.')
    pub = conn.public_config or {}
    resp = HttpResponse(teams_manifest.package(app_id, pub.get('bot_name') or 'Varic'),
                        content_type='application/zip')  # fmt: skip
    resp['Content-Disposition'] = 'attachment; filename="varic-teams.zip"'
    return resp
