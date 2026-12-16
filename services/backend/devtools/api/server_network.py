"""Settings › About for a workspace admin (R797 items 8, 9): the private-network allowlist this
server runs with, and the public IPs to give IT -- the app server's and each worker's.

READ-ONLY, ON PURPOSE. Both are set in each server's own config (`/etc/varic/varic.env` on the
app server, `/etc/varic-host/host.env` on a worker); nothing a member, an admin or an AI does in
the app changes them. A private address is never shown as a public IP: a worker's is the address
nginx saw it connect from when that is public, else the one its own host.env names, else none.
The app server's is its own VARIC_PUBLIC_IP, else the one it detected (`devtools/public_ip.py`).

`router` IS api.py's router, so these routes register on import (`api/__init__.py`'s tail).
"""

from ninja.errors import HttpError

from credentials_core import private_reach

from .. import api, boxes, public_ip
from ..schemas import ServerNetworkOut

APP_CONFIG_LINE = 'VARIC_PUBLIC_IP=<public IP> in /etc/varic/varic.env'
WORKER_CONFIG_LINE = 'VARIC_PUBLIC_IP=<public IP> in /etc/varic-host/host.env'

router = api.router


def _worker(host, digest):
    ip, source = host.observed_ip, 'observed'
    if not ip:
        ip, source = host.configured_public_ip, 'config'
    return {
        'name': host.name,
        'ip': ip or None,
        'source': source if ip else None,
        'seen_at': host.observed_at.isoformat() if host.observed_at else None,
        'list_matches': None if host.allow_digest is None else host.allow_digest == digest,
        'config_line': WORKER_CONFIG_LINE,
    }


@router.get('/workspaces/{workspace_id}/server-network/', response=ServerNetworkOut)
def server_network(request, workspace_id: int):
    """Workspace owners and admins only; anyone else gets the 404 a missing workspace gets."""
    try:
        workspace = api._workspace_admin_or_403(request, workspace_id)
    except HttpError:
        raise HttpError(404, 'Workspace not found') from None
    policy = private_reach.current()
    app_ip, app_source = public_ip.app_server()
    return {
        'allowlist': {
            'set': policy.set,
            'entries': policy.describe(),
            'config_key': private_reach.ENV,
        },
        'app_server': {
            'ip': app_ip,
            'source': app_source,
            'config_line': APP_CONFIG_LINE,
        },
        'workers': [_worker(h, policy.digest) for h in boxes.servers(workspace)],
    }
