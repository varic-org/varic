"""Renew every signed-in connection a run is about to offer, BEFORE it is offered.

A token that expires mid-step fails as a 401 in the middle of an investigation, which reads as
a broken server. So both planes' source adapters pass their rows through `fresh` first: a row
whose access token will not outlive the longest a step may run (plus five minutes) is renewed
now, on the server, and the run dials with the new one.

ONE WINNER. Two runs can start together on one expiring row, and a server that rotates refresh
tokens kills the first renewal's token with the second call. So the renewal re-reads the row
under its lock (`select_for_update` on Postgres; SQLite's IMMEDIATE transaction serialises
writers) and renews only if it is still stale — the loser finds the winner's token.

A DEPARTED SIGNER'S GRANT IS NOT USED. A row whose `connected_by_id` is no longer a member
(`flow.left`, the same test the row's status reads as `left`) is marked `CONNECTOR_LEFT` and
never renewed — no vendor call is made with their refresh token. Its tokens stay on the row: a
teammate's Reconnect replaces them, and re-adding the member makes them good again.

THREE OUTCOMES, each one the run can say out loud:
  - renewed: the new tokens are written (the rotated refresh token replaces the old one);
  - the grant is gone (`invalid_grant`, any 400/401): the row is marked expired and its tokens
    cleared, so the resolver names who has to sign in again;
  - the server could not be reached: nothing is written, and the row is marked `RENEW_FAILED`
    for this run only — the resolver names it, and the next run tries again.
"""

import time

from django.db import transaction

from credentials_core import GRANT_EXPIRED
from credentials_core.provenance import AUTH, OAUTH
from credentials_core.sources import CONNECTOR_LEFT, RENEW_FAILED, address
from integrations.mcp import oauth
from llm_core.sources.budget import DEFAULT_MINUTE_CAP

from . import flow, net, store

#: Renew when the token would not outlive a step at its default wall-clock ceiling, plus five
#: minutes for the handshake and the clock skew between us and the server.
MARGIN = DEFAULT_MINUTE_CAP * 60 + 300


def _stale(tokens, now):
    """Malformed tokens (not a dict, a non-numeric expiry) are never stale: the resolver reads
    them as nobody signed in, rather than this pass crashing the run."""
    if not isinstance(tokens, dict) or not isinstance(tokens.get('expires_at'), (int, float)):
        return False
    return bool(tokens.get('access_token')) and tokens['expires_at'] < now + MARGIN


def _due(row, selected, now):
    cfg = row.get('public_config') or {}
    return (
        cfg.get(AUTH) == 'oauth'
        and not row.get(CONNECTOR_LEFT)
        and row.get('enabled', True)
        and (selected is None or str(row.get('id')) in selected)
        and _stale((row.get('secret_config') or {}).get(OAUTH) or {}, now)
    )


def fresh(rows, selected=None, http=None, now=None):
    """`rows` with every due signed-in row renewed. Rows that are not due — a pasted-header
    row, a turned-off one, one the step did not select, one with time left — pass through
    untouched and cost no request."""
    now = time.time() if now is None else now
    rows = [_departed(row) for row in rows]
    due = {row['id'] for row in rows if _due(row, selected, now)}
    if not due:
        return rows
    own = http is None
    http = net.guarded() if own else http
    try:
        return [_renew(row, http, now) if row['id'] in due else row for row in rows]
    finally:
        if own:
            http.close()


def _departed(row):
    cfg = row.get('public_config') or {}
    tokens = (row.get('secret_config') or {}).get(OAUTH)
    signed = cfg.get(OAUTH)
    if cfg.get(AUTH) != 'oauth' or not isinstance(tokens, dict) or not tokens.get('access_token'):
        return row
    who = signed.get('connected_by_id') if isinstance(signed, dict) else None
    return {**row, CONNECTOR_LEFT: True} if flow.left(row.get('workspace_id'), who) else row


def _renew(row, http, now):
    from ..models import Connection

    signed = (row.get('public_config') or {}).get(OAUTH)
    signed = signed if isinstance(signed, dict) else {}
    try:
        # Outside the lock: the lock is held across the token call only.
        meta = oauth.server_metadata(http, signed.get('issuer'))
        with transaction.atomic():
            conn = Connection.objects.select_for_update().get(pk=row['id'])
            secret = conn.secret_config
            tokens = secret.get(OAUTH) or {}
            if _stale(tokens, now):
                _refresh(
                    conn, secret, tokens, meta, http, now, signed.get('resource') or address(row)
                )
    except oauth.OAuthError:
        return {**row, RENEW_FAILED: True}
    return {**row, 'public_config': conn.public_config, 'secret_config': conn.secret_config}


def _refresh(conn, secret, tokens, meta, http, now, resource):
    try:
        if not tokens.get('refresh_token'):
            raise oauth.InvalidGrant('no refresh token')
        got = oauth.refresh(
            http, meta, refresh_token=tokens['refresh_token'], client_id=tokens.get('client_id'),
            resource=resource, client_secret=tokens.get('client_secret'), now=now,
        )  # fmt: skip
    except oauth.InvalidGrant as exc:
        if isinstance(exc, oauth.InvalidClient):
            store.forget(meta['issuer'], tokens.get('client_id'))
        conn.public_config = {**conn.public_config, GRANT_EXPIRED: True}
        secret.pop(OAUTH, None)
        conn.secret_config = secret
        conn.save(update_fields=['public_config', 'secret_config_enc', 'updated_at'])
        return
    secret[OAUTH] = {**tokens, **got}
    conn.secret_config = secret
    conn.save(update_fields=['secret_config_enc', 'updated_at'])
