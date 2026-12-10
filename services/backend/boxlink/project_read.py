"""A member's desktop reads the team's PROJECTS' code through this server.

  GET  /llm/projects        Authorization: Bearer vmp_…
    -> 200 {"projects": [{"id", "name", "repo"}]}
  POST /llm/project/read    Authorization: Bearer vmp_…    {"project": <id>, "tool", "args"}
    -> 200 {"text", "is_error"}

The desktop's AI Chat lists the workspace's cloud projects beside this computer's and reads a
ticked one's code where it already is: its box, through the same `box_code` reader the
project's own chat reads it with. The body names one of `TOOLS` and a project id, never a
command, a box or a path outside the project's checkout (the box confines every read to it).

Opened by a member's team pass, exactly as `github_read` opens it: live, a member's (a job
token opens nothing here), an ACTIVE membership read on every call, the member's own rate
bucket. WHICH PROJECTS is `chat_projects.readable` — the rule the project's own chat lists by.
Refusals are the proxy's shape: 400 not a read this route serves · 401 the pass · 404 not a
project this pass may read · 429 the bucket.
"""

from __future__ import annotations

import json
import logging

from asgiref.sync import sync_to_async
from django.db import close_old_connections
from starlette.responses import JSONResponse

from devtools import llm_tokens

from . import llm_limits
from .llm_proxy import _job_token, _refuse, _still_member

log = logging.getLogger('varic.boxlink.projects')

#: The reads a desktop may ask of a project, and the arguments each takes.
TOOLS = {
    'read_file': ('path',),
    'grep_code': ('pattern', 'extension', 'path'),
    'head': (),
}
MAX_BODY = 16 * 1024
SIGN_IN = 'Sign in to your Varic server again in the desktop app.'
NOT_READABLE = (
    'Project {id} is not one this pass may read: it is not in this workspace, was deleted, '
    'or has no box.'
)


def _asked(raw: bytes):
    """`(project id, tool, args)` for a body that names one of the reads, else None."""
    if len(raw) > MAX_BODY:
        return None
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    project, tool, args = body.get('project'), body.get('tool'), body.get('args', {})
    if isinstance(project, bool) or not isinstance(project, int):
        return None
    if tool not in TOOLS or not isinstance(args, dict):
        return None
    clean = {k: str(args[k]) for k in TOOLS[tool] if args.get(k) not in (None, '')}
    return project, tool, clean


def _member(plain: str):
    """The pass row, or a refusal. Sync: ORM."""
    token = llm_tokens.resolve(plain)
    if token is None:
        return _refuse(
            401, 'authentication_error', f'This team pass is not valid any more. {SIGN_IN}'
        )
    if token.kind != token.Kind.MEMBER:
        return _refuse(
            403, 'permission_error', 'Only a member’s team pass reads the team’s projects.'
        )
    if not _still_member(token):
        return _refuse(401, 'authentication_error', 'You are no longer in this workspace.')
    return token


def _list(plain: str):
    from devtools import box_code, chat_projects

    try:
        token = _member(plain)
        if isinstance(token, JSONResponse):
            return token
        rows = chat_projects.readable(token.user, token.workspace)
        return {
            'projects': [
                {
                    'id': p.id,
                    'name': p.name,
                    'repo': p.github_repo or '',
                    'online': box_code.online(p.box),
                }
                for p in rows
            ]
        }
    finally:
        close_old_connections()


def _find(plain: str, project_id: int):
    """`(pass row, project)` or a refusal. Sync: ORM, on the thread the ORM calls share."""
    from devtools import chat_projects

    try:
        token = _member(plain)
        if isinstance(token, JSONResponse):
            return token
        project = chat_projects.readable(token.user, token.workspace).filter(pk=project_id).first()
        if project is None:
            return _refuse(404, 'not_found_error', NOT_READABLE.format(id=project_id))
        return token, project
    finally:
        close_old_connections()


def _ask(project, tool: str, args: dict) -> dict:
    """One read on the project's box (`box_code`): the box channel, no ORM -- `project.box`
    came with the lookup."""
    from devtools import box_code

    reader = box_code.reader_for(project)
    if tool == 'head':
        head = getattr(reader, '_head', None)
        data, err = head() if head is not None else ({}, 'offline')
        sha = '' if err else str((data or {}).get('sha') or '')
        return {'text': sha, 'is_error': not sha, 'offline': bool(reader.offline)}
    if tool == 'read_file':
        text = reader.read(args.get('path', ''))
    else:
        text = reader.grep(
            args.get('pattern', ''), extension=args.get('extension'), path=args.get('path')
        )
    text = str(text)
    return {'text': text, 'is_error': text.startswith(('[error]', '[unavailable]'))}


async def _limited(plain: str):
    """A refusal when this pass's bucket is empty, else None. The bucket is keyed by the pass
    row, so it is read after admission."""
    token = await sync_to_async(lambda: llm_tokens.resolve(plain))()
    if token is None:
        return None  # admission refuses it with the reason
    wait = await llm_limits.take(llm_tokens.bucket_key(token))
    if wait:
        return _refuse(
            429, 'rate_limit_error', 'Too many calls for this pass.', {'retry-after': str(wait)}
        )
    return None


async def projects_list(request):
    plain = _job_token(request.headers)
    got = await sync_to_async(_list)(plain)
    if isinstance(got, JSONResponse):
        return got
    return JSONResponse(got, headers={'cache-control': 'no-store'})


async def project_read(request):
    asked = _asked(await request.body())
    if asked is None:
        return _refuse(
            400,
            'invalid_request_error',
            'Not a project read this server offers. Send {"project": <id>, "tool", "args"} with '
            'one of: ' + ', '.join(TOOLS) + '.',
        )  # fmt: skip
    project_id, tool, args = asked
    plain = _job_token(request.headers)
    limited = await _limited(plain)
    if limited is not None:
        return limited
    found = await sync_to_async(_find)(plain, project_id)
    if isinstance(found, JSONResponse):
        return found
    token, project = found
    # Off the one thread the ORM calls share: a slow box must not hold up the model proxy.
    answer = await sync_to_async(_ask, thread_sensitive=False)(project, tool, args)
    log.info(
        'project read: member=%s workspace=%s project=%s %s %s',
        token.user_id, token.workspace_id, project_id, tool, 'error' if answer['is_error'] else 'ok',
    )  # fmt: skip
    return JSONResponse(answer, headers={'cache-control': 'no-store'})
