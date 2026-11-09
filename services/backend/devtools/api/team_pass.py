"""`/workspaces/{id}/team-pass/`: the desktop shell mints and revokes a member's team pass
(`devtools.team_pass`). Hosted only: the desktop profile has no team keys to lend, so 404.

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from django.http import HttpResponse
from ninja.errors import HttpError

from .. import api, local_box, team_pass
from .members import _workspace_member_or_403

router = api.router


def _hosted_member(request, workspace_id: int):
    if local_box.on_this_computer():
        raise HttpError(404, 'Not found')
    return _workspace_member_or_403(request, workspace_id).workspace


@router.post('/workspaces/{workspace_id}/team-pass/')
def mint_team_pass(request, workspace_id: int, response: HttpResponse):
    """TeamPassOut: {token, prefix, vendors, base_urls, expires_at, spend_cap_usd, workspace,
    server} -- `server` the team model server's models and Test results, never its address."""
    workspace = _hosted_member(request, workspace_id)
    response['Cache-Control'] = 'no-store'
    try:
        return team_pass.mint(request.user, workspace)
    except team_pass.Throttled as exc:
        raise HttpError(429, str(exc)) from None


@router.delete('/workspaces/{workspace_id}/team-pass/')
def revoke_team_pass(request, workspace_id: int):
    """Revokes every pass the caller holds for this workspace (sign-out, switch)."""
    return {'revoked': team_pass.revoke(request.user, _hosted_member(request, workspace_id))}
