"""Connect with sign-in, the callback: where the vendor sends the browser back.

`auth=None` and only ever redirects, like `api_workflow_github_oauth_callback.py`, whose
guards this copies. Trust comes from the SIGNED state (`flow.SALT`, 15 minutes) plus the
row's own single-use nonce, and completion is bound to the person who pressed Connect: the
session riding the vendor's top-level redirect must be theirs.

Two exceptions to that binding, both the GitHub callback's:
  - the desktop app's cloud view opens the sign-in in the SYSTEM browser, which is often
    signed in to nothing here. That arrival is sent through `/sign-in/finish` — behind the
    session gate — and comes back once with `resumed=1`; it spends nothing on the way;
  - the desktop app's own backend (`on_this_computer`): the browser is on the same machine,
    talking to 127.0.0.1, and holds no session for it. The signed state and the nonce are
    the binding there.

Where the browser lands: the Integrations page that pressed Connect
(`/devtools?tab=integrations&signin=connected|error&conn=<id>&code=<error_code>`); from the
desktop app, `/sign-in/return` — a page outside every gate that says what happened — or,
from its cloud view on success, `/open`, which brings the app forward.
"""

import logging

from devtools.local_box import on_this_computer

from .api_workflow_ns import aw
from .mcp_oauth import flow, urls
from .models import Connection

router = aw.router
logger = logging.getLogger('varic.agentbuilder')


def _loads(state, max_age=flow.WINDOW):
    from django.core import signing

    return signing.loads(state or '', salt=flow.SALT, max_age=max_age)


def _back(conn_id=None, code='', desktop=False):
    """Every exit. `code` is '' for success, else an error code — never a token or a state."""
    from django.http import HttpResponseRedirect

    if code:
        logger.warning('[mcp-oauth] refused: %s', code)
    status = 'error' if code else 'connected'
    if desktop and not code and not on_this_computer():
        return HttpResponseRedirect(urls.landing('/open'))
    if desktop or on_this_computer():
        return HttpResponseRedirect(urls.landing('/sign-in/return', signin=status, code=code))
    return HttpResponseRedirect(
        urls.landing('/devtools', tab='integrations', signin=status, conn=conn_id, code=code)
    )


def _initiator(request, data, conn):
    """The person who pressed Connect, if this request may finish for them and they may still
    change the row (`manageable_q`, as `_owned_connection`); else None."""
    from django.contrib.auth import get_user_model

    from devtools.connection_scope import manageable_q

    if on_this_computer():
        user = get_user_model().objects.filter(id=data.get('user_id')).first()
    elif request.user.is_authenticated and request.user.id == data.get('user_id'):
        user = request.user
    else:
        return None
    if user is None or not Connection.objects.filter(manageable_q(user), id=conn.id).exists():
        return None
    return user


@router.get('/connections/oauth/callback/', auth=None)
def mcp_oauth_callback(
    request,
    code: str = None,
    state: str = None,
    iss: str = None,
    error: str = None,
    resumed: str = None,
):
    from urllib.parse import urlencode

    from django.core import signing
    from django.http import HttpResponseRedirect

    try:
        data = _loads(state)
    except signing.BadSignature:
        return _back(code=flow.OTHER)
    desktop = bool(data.get('desktop'))
    conn = Connection.objects.filter(id=data.get('conn_id')).first()
    if conn is None:
        return _back(code=flow.OTHER, desktop=desktop)

    if not on_this_computer() and not request.user.is_authenticated and desktop and not resumed:
        # Spends nothing: the code and the nonce stay unused, the state is forwarded as it
        # came, and the resumed request meets every guard below with a session to compare.
        forward = {'code': code, 'state': state, 'iss': iss, 'error': error}
        q = urlencode({k: v for k, v in forward.items() if v})
        return HttpResponseRedirect(urls.landing('/sign-in/finish') + f'?{q}')
    user = _initiator(request, data, conn)
    if user is None:
        return _back(conn.id, flow.OTHER, desktop)

    if error:
        flow.record_refusal(conn, data.get('nonce'), error)
        return _back(conn.id, flow.ACCESS_DENIED if error == 'access_denied' else flow.OTHER,
                     desktop)  # fmt: skip
    pending = flow.take_pending(conn, data.get('nonce'))
    if pending is None:
        return _back(conn.id, flow.OTHER, desktop)
    if not code:
        return _back(conn.id, flow._fail(conn, flow.OTHER), desktop)
    return _back(conn.id, flow.finish(conn, pending, user, code, iss), desktop)
