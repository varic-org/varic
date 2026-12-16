"""A member's desktop queries the team's SQL databases through this server.

  POST /llm/databases/read    Authorization: Bearer vmp_…    {"connection_id", "sql", "limit"}
    -> 200 {"rows", "read_only"}  or  200 {"error"}: the database refused it, in a sentence

The desktop's AI Chat and agents query the databases the workspace connected on its
Integrations page. The password stays here: the statement runs through the owned engine
(`integrations.database.live`), whose read path opens the session read-only and rolls the
transaction back, so nothing a body sends can write (`team_databases.fetch`).

Opened by a member's team pass, exactly as `github_read` opens it: live, a member's (a job token
opens nothing here), an ACTIVE membership read on every call, the member's own rate bucket.
Refusals are the proxy's shape and say what to do: 400 not a query this route serves · 401 the
pass · 404 not a database of this workspace switched on · 409 not usable · 429 the bucket.
"""

from __future__ import annotations

import json
import logging

from asgiref.sync import sync_to_async
from django.db import close_old_connections
from starlette.responses import JSONResponse

from devtools import llm_tokens, team_databases
from integrations.database import chat_tool as chat_db

from . import llm_limits
from .llm_proxy import _job_token, _refuse, _still_member

log = logging.getLogger('varic.boxlink.databases')

#: One statement and a connection id.
MAX_BODY = 64 * 1024
SIGN_IN = 'Sign in to your Varic server again in the desktop app.'
SHAPE = (
    'Not a query this server runs. Send {"connection_id": <id>, "sql": "<one statement>"}, '
    'with an optional "limit".'
)


def _asked(raw: bytes):
    """`(connection id, sql, limit)` for a body that names one query, else None."""
    if len(raw) > MAX_BODY:
        return None
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    cid, sql, limit = body.get('connection_id'), body.get('sql'), body.get('limit', chat_db.ROW_CAP)
    if isinstance(cid, bool) or not isinstance(cid, int):
        return None
    if not isinstance(sql, str) or not sql.strip():
        return None
    if isinstance(limit, bool) or not isinstance(limit, int):
        return None
    return cid, sql, limit


def _admit(plain: str, connection_id: int):
    """(pass row, the database's plain row) or a refusal. Sync: ORM."""
    try:
        token = llm_tokens.resolve(plain)
        if token is None:
            return _refuse(
                401, 'authentication_error', f'This team pass is not valid any more. {SIGN_IN}'
            )
        if token.kind != token.Kind.MEMBER:
            return _refuse(
                403, 'permission_error', 'Only a member’s team pass queries the team’s databases.'
            )
        if not _still_member(token):
            return _refuse(401, 'authentication_error', 'You are no longer in this workspace.')
        row, status, why = team_databases.acting(token.workspace, connection_id)
        if row is None:
            kind = 'not_found_error' if status == 404 else 'invalid_request_error'
            return _refuse(status, kind, why)
        return token, row
    finally:
        close_old_connections()


async def database_read(request):
    asked = _asked(await request.body())
    if asked is None:
        return _refuse(400, 'invalid_request_error', SHAPE)
    connection_id, sql, limit = asked
    admitted = await sync_to_async(_admit)(_job_token(request.headers), connection_id)
    if isinstance(admitted, JSONResponse):
        return admitted
    token, row = admitted
    wait = await llm_limits.take(llm_tokens.bucket_key(token))
    if wait:
        return _refuse(
            429, 'rate_limit_error', 'Too many calls for this pass.', {'retry-after': str(wait)}
        )
    # Off the one thread the ORM calls share: a slow database must not hold up the model proxy.
    answer = await sync_to_async(team_databases.fetch, thread_sensitive=False)(row, sql, limit)
    # The statement is not logged: it can carry the values a person asked about.
    log.info(
        'database read: member=%s workspace=%s connection=%s %s',
        token.user_id, token.workspace_id, connection_id, 'error' if 'error' in answer else 'ok',
    )  # fmt: skip
    return JSONResponse(answer, headers={'cache-control': 'no-store'})
