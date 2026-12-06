"""A member's desktop reads the team's GitHub through this server.

  POST /llm/github/read    Authorization: Bearer vmp_…    {"tool": "...", "args": {...}}
    -> 200 {"text", "is_error"}

The desktop's AI Chat asks about the repositories the workspace connected on its Integrations
page. The token stays here: the body names one of `github_chat`'s eight fixed reads and its
arguments, never a URL, a path or a method, and the answer is built from GitHub's response.

Opened by a member's team pass, checked as the model proxy checks it (`llm_proxy`): live, a
member's (a job token opens nothing here), an ACTIVE membership read on every call, and the
member's own rate bucket in that workspace. Refusals are the proxy's shape and say what to do:
400 not a read this route serves · 401 the pass · 409 no usable GitHub · 429 the bucket.
"""

from __future__ import annotations

import json
import logging

from asgiref.sync import sync_to_async
from django.db import close_old_connections
from starlette.responses import JSONResponse

from agentbuilder.integrations import github_chat
from devtools import llm_tokens, team_github

from . import llm_limits
from .llm_proxy import _job_token, _refuse, _still_member

log = logging.getLogger('varic.boxlink.github')

#: A read is a tool name and a few short arguments.
MAX_BODY = 16 * 1024
SIGN_IN = 'Sign in to your Varic server again in the desktop app.'


def _asked(raw: bytes):
    """`(tool, args)` for a body that names one of the reads, else None."""
    if len(raw) > MAX_BODY:
        return None
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    tool, args = body.get('tool'), body.get('args', {})
    if not isinstance(tool, str) or tool not in github_chat._READS or not isinstance(args, dict):
        return None
    return tool, args


def _admit(plain: str):
    """(pass row, the workspace's GitHub token) or a refusal. Sync: ORM."""
    try:
        token = llm_tokens.resolve(plain)
        if token is None:
            return _refuse(
                401, 'authentication_error', f'This team pass is not valid any more. {SIGN_IN}'
            )
        if token.kind != token.Kind.MEMBER:
            return _refuse(
                403, 'permission_error', 'Only a member’s team pass reads the team’s GitHub.'
            )
        if not _still_member(token):
            return _refuse(401, 'authentication_error', 'You are no longer in this workspace.')
        github, why = team_github.acting(token.workspace)
        if github is None:
            return _refuse(409, 'invalid_request_error', why)
        return token, github
    finally:
        close_old_connections()


async def github_read(request):
    asked = _asked(await request.body())
    if asked is None:
        return _refuse(
            400,
            'invalid_request_error',
            'Not a GitHub read this server offers. Send {"tool", "args"} with one of: '
            + ', '.join(github_chat._READS) + '.',
        )  # fmt: skip
    tool, args = asked
    admitted = await sync_to_async(_admit)(_job_token(request.headers))
    if isinstance(admitted, JSONResponse):
        return admitted
    token, github = admitted
    wait = await llm_limits.take(llm_tokens.bucket_key(token))
    if wait:
        return _refuse(
            429,
            'rate_limit_error',
            'Too many calls for this pass.',
            {'retry-after': str(wait)},
        )
    # Off the one thread the ORM calls share: a slow GitHub must not hold up the model proxy.
    answer = await sync_to_async(team_github.call, thread_sensitive=False)(github, tool, args)
    log.info(
        'github read: member=%s workspace=%s %s %s',
        token.user_id,
        token.workspace_id,
        tool,
        'down' if 'down' in answer else 'error' if answer['is_error'] else 'ok',
    )
    if 'down' in answer:
        return _refuse(409, 'invalid_request_error', answer['down'])
    return JSONResponse(answer, headers={'cache-control': 'no-store'})
