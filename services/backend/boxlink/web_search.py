"""A member's desktop searches the web through this server.

  POST /llm/web/search    Authorization: Bearer vmp_…    {"queries": ["…", …]}
    -> 200 {"results": [{"title", "url", "snippet"}], "unresponsive": ["google"]}

The desktop has no search service of its own; this server runs SearXNG beside it, on the
internal network only (`VARIC_SEARXNG_URL`). The body is 1–3 short queries, never a URL.

Opened by a member's team pass, checked as the model proxy checks it (`llm_proxy`): live, a
member's (a job token opens nothing here), an ACTIVE membership read on every call, and the
member's own rate bucket in that workspace. Refusals are the proxy's shape and say what to do:
400 not 1–3 queries · 401 the pass · 403 a job token · 429 the bucket · 503 no search here ·
502 search did not answer. The queries are never logged.
"""

from __future__ import annotations

import json
import logging

from asgiref.sync import sync_to_async
from django.conf import settings
from django.db import close_old_connections
from starlette.responses import JSONResponse

from devtools import llm_tokens, team_web

from . import llm_limits
from .llm_proxy import _job_token, _refuse, _still_member

log = logging.getLogger('varic.boxlink.web')

MAX_BODY = 4 * 1024
MOST_QUERIES = 3
QUERY_CHARS = 300
SIGN_IN = 'Sign in to your Varic server again in the desktop app.'


def _asked(raw: bytes):
    """The queries a body names, when it is 1–3 short strings; else None."""
    if len(raw) > MAX_BODY:
        return None
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    queries = body.get('queries') if isinstance(body, dict) else None
    if not isinstance(queries, list) or not 1 <= len(queries) <= MOST_QUERIES:
        return None
    if not all(isinstance(q, str) and q.strip() and len(q) <= QUERY_CHARS for q in queries):
        return None
    return [q.strip() for q in queries]


def _admit(plain: str):
    """The pass row, or a refusal. Sync: ORM."""
    try:
        token = llm_tokens.resolve(plain)
        if token is None:
            return _refuse(
                401, 'authentication_error', f'This team pass is not valid any more. {SIGN_IN}'
            )
        if token.kind != token.Kind.MEMBER:
            return _refuse(403, 'permission_error', 'Only a member’s team pass searches the web.')
        if not _still_member(token):
            return _refuse(401, 'authentication_error', 'You are no longer in this workspace.')
        return token
    finally:
        close_old_connections()


async def web_search(request):
    queries = _asked(await request.body())
    if queries is None:
        return _refuse(
            400,
            'invalid_request_error',
            f'Send {{"queries": [...]}}: 1 to {MOST_QUERIES} queries of at most '
            f'{QUERY_CHARS} characters.',
        )
    token = await sync_to_async(_admit)(_job_token(request.headers))
    if isinstance(token, JSONResponse):
        return token
    wait = await llm_limits.take(llm_tokens.bucket_key(token))
    if wait:
        return _refuse(
            429, 'rate_limit_error', 'Too many calls for this pass.', {'retry-after': str(wait)}
        )
    if not settings.VARIC_SEARXNG_URL:
        return _refuse(503, 'api_error', team_web.NOT_HERE)
    # Off the one thread the ORM calls share: a slow search must not hold up the model proxy.
    answer = await sync_to_async(team_web.search_here, thread_sensitive=False)(queries)
    log.info(
        'web search: member=%s workspace=%s queries=%d %s',
        token.user_id,
        token.workspace_id,
        len(queries),
        'down' if 'down' in answer else 'ok',
    )
    if 'down' in answer:
        return _refuse(502, 'api_error', answer['down'])
    return JSONResponse(answer, headers={'cache-control': 'no-store'})
