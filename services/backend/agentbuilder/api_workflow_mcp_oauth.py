"""Connect an MCP server with sign-in (MCP authorization): start, poll, sign out.

Session-authed and JSON, like `api_workflow_slack_oauth.py`'s start; the browser's way back
is `api_workflow_mcp_oauth_callback.py`, which is `auth=None` and only redirects. The
protocol is `integrations.mcp.oauth`; what a row holds while and after someone signs in is
`agentbuilder.mcp_oauth.flow`.

Any member who may change a row may (re)connect it, and the grant becomes theirs: the row
says who connected it, and steps act as that person at the vendor.

THE PATHS SAY `connections/oauth`, never `mcp`: the frontend names every path it calls, and
the word is kept out of every screen file but the Sources door (`mcp_word.test.mjs`).
"""

from ninja.errors import HttpError

from credentials_core.provenance import AUTH
from credentials_core.sources import address
from devtools.connection_scope import refused_address, visible

from .api_workflow_ns import aw
from .api_workflow_schemas import SignInProbeIn, SignInStartIn, SignInStartOut, SignInStatusOut
from .mcp_oauth import flow, guard
from .models import Connection

router = aw.router


def _free_name(workspace, base):
    """`base`, or `base 2`, `base 3`… — a second sign-in to one vendor is a second org."""
    taken = set(visible(None, workspace).values_list('name', flat=True))
    if base not in taken:
        return base
    n = 2
    while f'{base} {n}' in taken:
        n += 1
    return f'{base} {n}'


def _new_row(request, data):
    from integrations.mcp import preset_for

    workspace = guard.workspace_for(request, data)
    extra = {}
    if data.preset_id:
        preset = preset_for(data.preset_id)
        if preset is None or 'oauth' not in preset.auth_modes:
            raise HttpError(404, 'No such sign-in.')
        url, name, extra = preset.url, _free_name(workspace, preset.name), {'preset': preset.id}
    else:
        url, name = data.url.strip(), data.name.strip()
        if not name or not url.lower().startswith(('https://', 'http://')):
            raise HttpError(422, 'Give the connection a name and an https address.')
        if visible(None, workspace).filter(name=name).exists():
            raise HttpError(422, f'A connection called “{name}” already exists. Give this one another name.')  # fmt: skip
    transport = 'sse' if url.lower().rstrip('/').endswith('/sse') else 'http'
    public = {'transport': transport, 'url': url, **extra, AUTH: 'oauth'}
    guard.refuse_address(public)
    conn = Connection(owner=request.user, workspace=workspace, integration='http', name=name,
                      public_config=public)  # fmt: skip
    conn.save()
    return conn


@router.post('/connections/oauth/start/', response=SignInStartOut)
def mcp_oauth_start(request, data: SignInStartIn):
    """Begin a sign-in: make the row when there is none, ask the server where to sign in,
    and answer the page to send the browser to. Reconnect is this call with `conn_id`."""
    if data.conn_id is not None:
        conn = aw._owned_connection(request, data.conn_id)
        if not address({'public_config': conn.public_config}):
            raise HttpError(400, 'This connection has no address to sign in to.')
    else:
        conn = _new_row(request, data)
    url, code = flow.begin(conn, request.user, data.desktop)
    return {'conn_id': conn.id, 'authorize_url': url, 'error_code': code}


@router.post('/connections/oauth/probe/')
def mcp_oauth_probe(request, data: SignInProbeIn):
    """Whether the server at this address asks for a sign-in — the by-address form asks
    before it saves, and offers Connect instead of a headers box when it does."""
    url = data.url.strip()
    if not url.lower().startswith(('https://', 'http://')) or refused_address({'url': url}):
        return {'needs_oauth': False}
    return {'needs_oauth': flow.needs_sign_in(url)}


@router.get('/connections/{conn_id}/oauth/status/', response=SignInStatusOut)
def mcp_oauth_status(request, conn_id: int):
    return flow.status(aw._owned_connection(request, conn_id), request.user)


@router.post('/connections/{conn_id}/oauth/disconnect/', response=SignInStatusOut)
def mcp_oauth_disconnect(request, conn_id: int):
    """Sign out: revoke at the vendor, forget the tokens. The row stays, so anyone can
    connect it again; Remove is what deletes it."""
    conn = aw._owned_connection(request, conn_id)
    flow.sign_out(conn)
    return flow.status(conn, request.user)


@router.post('/connections/{conn_id}/oauth/cancel/', response=SignInStatusOut)
def mcp_oauth_cancel(request, conn_id: int):
    """Stop waiting for a sign-in in progress. A grant the row already holds is kept."""
    conn = aw._owned_connection(request, conn_id)
    flow.cancel(conn)
    return flow.status(conn, request.user)
