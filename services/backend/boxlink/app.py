"""boxlink's routes: the box's WebSocket, and the long-poll pair for proxies that strip Upgrade.

  WS   /box/ws/          Authorization: Bearer <box token>, X-Varic-Agent: <version>
  POST /box/rpc/poll/    hold <=25s, answer {"reqs": [req frames]}
  POST /box/rpc/reply/   {"results": [res frames]}
  POST /llm/github/read  a member's desktop reads the team's GitHub, with its team pass
                         (`github_read.py`)
  GET  /llm/projects     the team's projects a member's desktop chat may read, and
  POST /llm/project/read one read of a project's code on its box, same pass (`project_read.py`)
  POST /llm/databases/read one read-only query of a team database, same pass (`database_read.py`)
  POST /llm/web/search   a member's desktop searches the web, same pass (`web_search.py`)
  POST /llm/{vendor}/…   a box job's model calls, with a job token (`llm_proxy.py`)

Frames are JSON: `req` {id, op, args, deadline_ms} down; `res` {id, ok, data|error} up;
`ping`/`pong` both ways (the server pings every 15s, a pong keeps the box live); `hello`
{protocol, ops, projects} up, once, on connect.

Close codes: 4401 unknown or revoked token (the box stops retrying), 4403 the box is switched
off in Varic, 4409 a newer connection from the same box took over.
"""

import asyncio
import logging
import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from starlette.applications import Starlette  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402
from starlette.routing import Route, WebSocketRoute  # noqa: E402
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState  # noqa: E402

from . import auth  # noqa: E402
from . import bridge_async as bridge  # noqa: E402
from .database_read import database_read  # noqa: E402
from .github_read import github_read  # noqa: E402
from .llm_proxy import proxy  # noqa: E402
from .project_read import project_read, projects_list  # noqa: E402
from .web_search import web_search  # noqa: E402

log = logging.getLogger('varic.boxlink')

BAD_TOKEN, DISABLED, SUPERSEDED = 4401, 4403, 4409
PING_S = 15
PUMP_HOLD_S = 5
POLL_HOLD_S = 25

REVOKED = 'This worker token is not valid any more. Mint a new one in Varic.'
SWITCHED_OFF = 'This worker is switched off in Varic.'


def _token(headers) -> str:
    value = headers.get('authorization') or ''
    return value[7:].strip() if value[:7].lower() == 'bearer ' else ''


async def _close(ws: WebSocket, code: int):
    if (
        ws.application_state == WebSocketState.CONNECTED
        and ws.client_state == WebSocketState.CONNECTED
    ):
        try:
            await ws.close(code)
        except RuntimeError:
            pass  # the peer closed first


async def _receive(ws: WebSocket, holder: bridge.Holder):
    while True:
        frame = await ws.receive_json()
        kind = frame.get('t') if isinstance(frame, dict) else None
        if kind == 'res':
            await holder.reply(frame)
        elif kind == 'pong':
            if not await holder.refresh():
                holder.supersede()
                return
        elif kind == 'ping':
            await ws.send_json({'t': 'pong'})
        elif kind == 'hello':
            projects = [p for p in frame.get('projects') or [] if isinstance(p, dict)]
            log.info(
                'box=%s hello protocol=%s projects=%s',
                holder.box_id,
                frame.get('protocol'),
                [p.get('id') for p in projects],
            )
            await auth.arrived(holder.box_id)
            # No head = no copy on the box: chat would read nothing, so copy it now.
            missing = [
                p['id'] for p in projects if isinstance(p.get('id'), int) and not p.get('head')
            ]
            if missing:
                queued = await auth.heal(holder.box_id, missing)
                if queued:
                    log.info('box=%s has no copy of %s; queued one', holder.box_id, queued)


async def _pump(ws: WebSocket, holder: bridge.Holder):
    while not holder.stopped.is_set():
        for frame in await holder.take(PUMP_HOLD_S):
            await ws.send_json(frame)


async def _stopped(ws: WebSocket, holder: bridge.Holder):
    await holder.stopped.wait()
    await _close(ws, SUPERSEDED if holder.superseded else 1011)


async def _ping(ws: WebSocket):
    while True:
        await asyncio.sleep(PING_S)
        await ws.send_json({'t': 'ping'})


async def box_ws(ws: WebSocket):
    # Accept first: a close code only reaches the box on an open socket; refusing the
    # handshake would hand it a bare HTTP 403 it cannot tell from a proxy's.
    await ws.accept()
    host = await auth.box(_token(ws.headers))
    if host is None:
        log.warning('refused a box channel: unknown or revoked token')
        await _close(ws, BAD_TOKEN)
        return
    if not host.enabled:
        await _close(ws, DISABLED)
        return

    holder = await bridge.attach(host.id, 'ws')
    log.info('box=%s (%s) connected, agent %s', host.id, host.name, ws.headers.get('x-varic-agent'))
    pump = asyncio.create_task(_pump(ws, holder))
    loops = (_receive(ws, holder), _ping(ws), _stopped(ws, holder))
    tasks = [pump, *(asyncio.create_task(c) for c in loops)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect | RuntimeError):
                log.warning('box=%s channel ended: %r', host.id, exc)
    finally:
        # Stop the pump by flag, not by cancelling it mid-BLPOP: a cancelled pop can take a
        # request and lose it. The pump's current take returns within PUMP_HOLD_S and puts
        # back anything it popped after the stop.
        holder.stopped.set()
        for task in tasks[1:]:
            task.cancel()
        await asyncio.wait([pump], timeout=PUMP_HOLD_S + 1)
        pump.cancel()
        await bridge.detach(holder)
        await _close(ws, SUPERSEDED if holder.superseded else 1011)
        log.info('box=%s disconnected', host.id)


async def _host(request):
    host = await auth.box(_token(request.headers))
    if host is None:
        return None, JSONResponse({'detail': REVOKED}, status_code=401)
    if not host.enabled:
        return None, JSONResponse({'detail': SWITCHED_OFF}, status_code=403)
    return host, None


async def rpc_poll(request):
    host, refused = await _host(request)
    if refused:
        return refused
    holder = bridge.current(host.id)
    if holder is None or holder.kind != 'poll':
        holder = await bridge.attach(host.id, 'poll')
    elif not await holder.refresh():
        return JSONResponse({'detail': 'A newer connection from this worker took over.'}, 409)
    return JSONResponse({'reqs': await holder.take(POLL_HOLD_S)})


async def rpc_reply(request):
    host, refused = await _host(request)
    if refused:
        return refused
    body = await request.json()
    results = body.get('results') if isinstance(body, dict) else None
    if not isinstance(results, list):
        return JSONResponse({'detail': 'Expected {"results": [...]}.'}, status_code=400)
    holder = bridge.current(host.id)
    for frame in results:
        if holder is not None and isinstance(frame, dict):
            await holder.reply(frame)
    return JSONResponse({'ok': True})


app = Starlette(
    routes=[
        WebSocketRoute('/box/ws/', box_ws),
        Route('/box/rpc/poll/', rpc_poll, methods=['POST']),
        Route('/box/rpc/reply/', rpc_reply, methods=['POST']),
        Route('/llm/github/read', github_read, methods=['POST']),
        Route('/llm/databases/read', database_read, methods=['POST']),
        Route('/llm/projects', projects_list, methods=['GET']),
        Route('/llm/project/read', project_read, methods=['POST']),
        Route('/llm/web/search', web_search, methods=['POST']),
        Route('/llm/{vendor}/{path:path}', proxy, methods=['POST']),
    ]
)
