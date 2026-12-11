"""The Slack connection's routes under /api/agents/: its status, the own-app paste, the
approvers and the manifest. Slack is managed in Integrations; these are what it calls."""

from ninja import Body

from .. import agents_socket, slack_own_app, slack_status
from . import get_project_or_404
from .agents import _workspace, call, router


def _scope(request, project_id, workspace_id):
    if project_id is not None:
        return get_project_or_404(request, project_id), None
    return None, _workspace(request, workspace_id)


@router.get('/slack/')
def slack(request, project_id: int | None = None, workspace_id: int | None = None,
          channels: bool = False, fresh: bool = False):  # fmt: skip
    """The Slack connection: a project's, else its workspace's. `channels`: also the ones its
    bot is in (asked of Slack, kept a few minutes; `fresh`: now)."""
    project, workspace = _scope(request, project_id, workspace_id)
    return slack_status.status(project, workspace, channels=channels, fresh=fresh)


@router.put('/slack/')
def connect_slack(request, project_id: int | None = None, workspace_id: int | None = None,
                  data: dict = Body(...)):  # fmt: skip
    """Connect the workspace's own Slack app: {bot, app, approvers?, cloud_app_id?}, both
    tokens blank to disconnect. This backend's kind: a server's is the Cloud connection, the
    desktop app's This computer's. A refusal names the part to fix: {detail, code, slack,
    missing}."""
    project, workspace = _scope(request, project_id, workspace_id)
    bot, app = (str(data.get(k) or '').strip() for k in ('bot', 'app'))
    return call(agents_socket.save, project, request.user, bot, app, workspace,
                data.get('approvers'), str(data.get('cloud_app_id') or ''))  # fmt: skip


@router.put('/slack/approvers/')
def slack_approvers(request, project_id: int | None = None, workspace_id: int | None = None,
                    data: dict = Body(...)):  # fmt: skip
    """Slack user ids who may approve a paid run; empty: anyone in the channel."""
    project, workspace = _scope(request, project_id, workspace_id)
    return call(agents_socket.set_approvers, project, workspace, data.get('approvers'))


@router.get('/slack/manifest/')
def slack_manifest(request):
    return slack_own_app.manifest()
