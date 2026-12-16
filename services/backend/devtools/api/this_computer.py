"""This computer's link to the person's hosted workspace, for the desktop page.

    GET /api/devtools/this-computer/  -> {workspace, team: {online, vendors, reason, expires_at, github, databases}}

`workspace` is the active hosted workspace the app last pushed (`team_link`), or null before
the first push and after sign-out. `team.online` is a live team pass; the pass itself is never
answered. Declared on both profiles so the route table is one; hosted answers 404, as it has
no app pushing a pass.
"""

from django.conf import settings
from ninja.errors import HttpError

from .. import api, team_databases, team_github, team_link
from ..schemas.host import ThisComputerOut

router = api.router


def status() -> dict:
    link = team_link.current()
    if link is None:
        return {
            'workspace': None,
            'team': {'online': False, 'vendors': [], 'reason': 'signed_out', 'expires_at': None},
        }
    live = link.token is not None
    github = team_github.offered() if live else {}
    databases = team_databases.offered() if live else []
    return {
        'workspace': {'id': link.workspace_id, 'name': link.workspace_name},
        'team': {
            'online': live,
            'vendors': list(link.vendors) if live else [],
            'reason': link.reason,
            'expires_at': link.expires_at if live else None,
            'github': {k: github[k] for k in ('id', 'name', 'usable')} if github else None,
            'databases': [{k: d[k] for k in ('id', 'name', 'engine')} for d in databases],
        },
    }


@router.get('/this-computer/', response=ThisComputerOut)
def this_computer(request):
    if not getattr(settings, 'VARIC_HOST_TOKEN', ''):
        raise HttpError(404, 'Not Found')
    return status()
