"""The sign-in round trip on one connection: begin, finish, ask how it is going, sign out.

What a row holds while someone is signing in is `secret_config['pending']` — `{verifier,
nonce, redirect_uri, client_id, issuer, resource, created}` — secret because the verifier is
what turns a stolen code into tokens. A refusal leaves `{error, created}` there instead, so
the row that is polling can say which. Single use: the callback takes it off the row before
it spends the code.

Error codes the screen reads: `access_denied` (the person said no on the vendor's page),
`refused_address` (the vendor will not register varic for this server's own address — an
http address that is not this machine, most often) and `other`.
"""

import secrets
import time

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from credentials_core import (
    GRANT_EXPIRED,
    TOKEN_SCOPES,
    VALIDATED_AT,
    VALIDATION_ERROR,
    Verdict,
    stamps,
)
from credentials_core.provenance import AUTH, OAUTH
from credentials_core.sources import address
from integrations.mcp import oauth

from . import net, store, urls

PENDING = 'pending'
#: How long a sign-in may take — the signed state's age limit and the screen's polling window.
WINDOW = 15 * 60
SALT = 'mcp-oauth'

#: What a signed-in row says once its address moved (`guard.unsign_moved`): the grant was for
#: the old server.
MOVED = 'The address changed. Connect again to sign in.'

ACCESS_DENIED, REFUSED_ADDRESS, OTHER = 'access_denied', 'refused_address', 'other'
_STAMP_KEYS = (VALIDATED_AT, VALIDATION_ERROR, TOKEN_SCOPES)


def _save_secret(conn, secret):
    conn.secret_config = secret
    conn.save(update_fields=['secret_config_enc', 'updated_at'])


def _dict(value):
    """A stored sign-in field, or {} when it is anything but a dict: malformed reads as unsigned."""
    return value if isinstance(value, dict) else {}


def _locked(conn):
    from ..models import Connection

    return Connection.objects.select_for_update().get(pk=conn.pk)


def _fail(conn, code):
    """Leave `code` on the row, over what it holds NOW: a stale copy must not wipe the tokens a
    concurrent finish wrote."""
    with transaction.atomic():
        row = _locked(conn)
        _save_secret(row, {**row.secret_config, PENDING: {'error': code, 'created': time.time()}})
    conn.refresh_from_db()
    return code


def begin(conn, user, desktop):
    """`(authorize_url, '')`, or `('', error_code)` with the error left on the row."""
    from django.core import signing

    redirect = urls.redirect_uri()
    with net.guarded() as http:
        try:
            meta = oauth.discover(http, address({'public_config': conn.public_config}))
        except oauth.OAuthError:
            return '', _fail(conn, OTHER)
        try:
            client = store.client_for(http, meta, redirect)
        except oauth.OAuthDiscoveryError:
            return '', _fail(conn, REFUSED_ADDRESS)
        except oauth.OAuthError:
            return '', _fail(conn, OTHER)
    verifier, challenge = oauth.pkce()
    nonce = secrets.token_urlsafe(16)
    pending = {
        'verifier': verifier,
        'nonce': nonce,
        'redirect_uri': redirect,
        'client_id': client['client_id'],
        'issuer': meta['issuer'],
        'resource': meta['resource'],
        'created': time.time(),
    }
    _save_secret(conn, {**conn.secret_config, PENDING: pending})
    state = signing.dumps(
        {'conn_id': conn.id, 'user_id': user.id, 'nonce': nonce, 'desktop': bool(desktop)},
        salt=SALT,
    )
    return oauth.authorize_url(meta, client['client_id'], redirect, state, challenge,
                               meta['resource']), ''  # fmt: skip


def take_pending(conn, nonce):
    """The row's pending sign-in if `nonce` is its own — removed from the row either way it
    matched, so a code can be spent once. None when it is not this row's. Under the row's lock
    (as `refresh._renew`), so two callbacks for one nonce cannot both take it."""
    with transaction.atomic():
        row = _locked(conn)
        secret = row.secret_config
        pending = _dict(secret.get(PENDING))
        nonce_ok = isinstance(pending.get('nonce'), str) and pending['nonce']
        if not nonce_ok or not constant_time_compare(pending['nonce'], str(nonce or '')):
            return None
        secret.pop(PENDING)
        _save_secret(row, secret)
    conn.refresh_from_db()
    return pending


def finish(conn, pending, user, code, iss):
    """Spend `code`; `''` on success, else an error code left on the row."""
    from ..models import McpOAuthClient

    issuer, client_id = pending['issuer'], pending['client_id']
    cached = McpOAuthClient.objects.filter(issuer=issuer, client_id=client_id).first()
    client_secret = cached.client_secret if cached else None
    with net.guarded() as http:
        try:
            meta = oauth.server_metadata(http, issuer)
            oauth.check_iss(meta, iss)
            tokens = oauth.exchange(
                http, meta, code=code, verifier=pending['verifier'], client_id=client_id,
                redirect_uri=pending['redirect_uri'], resource=pending['resource'],
                client_secret=client_secret,
            )  # fmt: skip
        except oauth.InvalidClient:
            # The code was minted for a client the server has forgotten: it cannot be rescued.
            # The next Connect registers again.
            store.forget(issuer, client_id)
            return _fail(conn, OTHER)
        except oauth.OAuthError:
            return _fail(conn, OTHER)
    from devtools.conversation_access import author_name

    now = timezone.now().isoformat()
    signed = {
        'issuer': issuer,
        'resource': pending['resource'],
        'connected_by_id': user.id,
        'connected_by_name': author_name(user),
        'connected_at': now,
        'scope': tokens.get('scope'),
    }
    public = {**conn.public_config, AUTH: 'oauth', OAUTH: signed}
    public.pop(GRANT_EXPIRED, None)
    conn.public_config = {**public, **stamps(Verdict(True, None, ''), now)}
    conn.secret_config = {
        **conn.secret_config,
        OAUTH: {**tokens, 'client_id': client_id, 'client_secret': client_secret},
    }
    conn.save(update_fields=['public_config', 'secret_config_enc', 'updated_at'])
    return ''


def record_refusal(conn, nonce, error):
    """The vendor sent the person back with `error=`: say so on the row, if it was this row's
    own pending sign-in."""
    if take_pending(conn, nonce) is not None:
        _fail(conn, ACCESS_DENIED if error == 'access_denied' else OTHER)


def left(workspace_id, user_id):
    """The one test of "the person who signed in is gone": the row's status says `left` on it
    and a run skips the grant on it (`refresh.fresh`), so the two can never disagree."""
    from devtools.models import WorkspaceMembership

    if workspace_id is None or user_id is None:
        return False
    return not WorkspaceMembership.objects.filter(
        workspace_id=workspace_id, user_id=user_id, status=WorkspaceMembership.Status.ACTIVE
    ).exists()


def status(conn, user, now=None):
    """What the row says while someone signs in, and after."""
    now = time.time() if now is None else now
    cfg = conn.public_config or {}
    secret = conn.secret_config
    signed = _dict(cfg.get(OAUTH))
    pending = _dict(secret.get(PENDING))
    out = {
        'state': 'needs_sign_in',
        'reason': '',
        'connected_by_name': signed.get('connected_by_name') or '',
        'connected_by_you': bool(signed) and signed.get('connected_by_id') == user.id,
        'connected_at': signed.get('connected_at'),
        'error_code': '',
    }
    created = pending.get('created')
    live = isinstance(created, (int, float)) and now - created < WINDOW
    if live and pending.get('error'):
        return {**out, 'state': 'error', 'error_code': pending['error']}
    if live:
        return {**out, 'state': 'waiting'}
    if cfg.get(GRANT_EXPIRED):
        return {**out, 'state': 'expired', 'reason': 'expired'}
    if _dict(secret.get(OAUTH)).get('access_token'):
        if left(conn.workspace_id, signed.get('connected_by_id')):
            return {**out, 'state': 'expired', 'reason': 'left'}
        return {**out, 'state': 'connected'}
    if cfg.get(VALIDATION_ERROR) == MOVED:
        return {**out, 'reason': 'moved'}
    return out


def cancel(conn):
    secret = conn.secret_config
    if secret.pop(PENDING, None) is not None:
        _save_secret(conn, secret)


def sign_out(conn):
    """Revoke at the vendor (best effort), forget the tokens, keep the row. A row nobody
    signed in to is left as it is."""
    if (conn.public_config or {}).get(AUTH) != 'oauth':
        return
    secret = conn.secret_config
    tokens = _dict(secret.pop(OAUTH, None))
    secret.pop(PENDING, None)
    issuer = _dict((conn.public_config or {}).get(OAUTH)).get('issuer')
    token = tokens.get('refresh_token') or tokens.get('access_token')
    if token and issuer:
        with net.guarded() as http:
            try:
                meta = oauth.server_metadata(http, issuer)
                oauth.revoke(http, meta, token, tokens.get('client_id'),
                             tokens.get('client_secret'))  # fmt: skip
            except oauth.OAuthError:
                pass
    public = dict(conn.public_config)
    for key in (OAUTH, GRANT_EXPIRED, *_STAMP_KEYS):
        public.pop(key, None)
    conn.public_config = public
    conn.secret_config = secret
    conn.save(update_fields=['public_config', 'secret_config_enc', 'updated_at'])


#: The first thing any client sends an MCP server. Answered 401 with a challenge naming its
#: resource metadata, the server wants a sign-in rather than a pasted header.
_INITIALIZE = {
    'jsonrpc': '2.0',
    'id': 1,
    'method': 'initialize',
    'params': {
        'protocolVersion': '2025-06-18',
        'capabilities': {},
        'clientInfo': {'name': 'varic', 'version': '1'},
    },
}


def needs_sign_in(url):
    """Whether the server at `url` asks for a sign-in. Anything else — no answer, an answer
    without the challenge — is False: the address is saved the way it always was."""
    import httpx

    try:
        with net.guarded() as http:
            response = http.post(url, json=_INITIALIZE,
                                 headers={'Accept': 'application/json, text/event-stream'})  # fmt: skip
    except (httpx.HTTPError, oauth.OAuthError):
        return False
    challenge = response.headers.get('WWW-Authenticate', '')
    return response.status_code == 401 and 'resource_metadata=' in challenge
