"""The socket side of the box RPC bridge: pop a box's requests, hand them over, push answers.

One `Holder` per live connection. A newer connection from the same box supersedes the older
(4409) AT ONCE: `attach` sets the old holder's `stopped` event on the old holder's own loop, and
a superseded holder never takes another request -- anything it popped in the same instant goes
back to the head of the list for the new one. Across processes the `box:{id}:live` key (the
owning connection's id) is checked before every hand-over, so a stale holder in another worker
requeues and stops the same way.

A request is admitted only while its deadline is ahead -- one that waited out a reconnect gap
is dropped, never executed late. Past `CAP` unanswered requests per box, the next is refused
at once with `busy`: a sentence the model can read beats a hang.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid

import redis.asyncio as aioredis
from django.conf import settings

from devtools.box_rpc import LIVE, LIVE_TTL_S, REQ, RES, RES_TTL_S

log = logging.getLogger('varic.boxlink')

CAP = 8
_ID = re.compile(r'^[0-9a-f]{32}$')

_client = None
_live: dict[int, Holder] = {}


def client():
    global _client
    if _client is None:
        _client = aioredis.Redis.from_url(settings.REDIS_URL)
    return _client


def _now_ms() -> int:
    return int(time.time() * 1000)


def _error(code: str, msg: str) -> dict:
    return {'ok': False, 'error': {'code': code, 'msg': msg}}


async def _push(rid: str, body: dict):
    r = client()
    await r.rpush(RES.format(rid), json.dumps(body))
    await r.expire(RES.format(rid), RES_TTL_S)


class Holder:
    def __init__(self, box_id: int, kind: str):
        self.box_id = box_id
        self.kind = kind  # 'ws' | 'poll'
        self.conn_id = uuid.uuid4().hex
        self.inflight: dict[str, int] = {}  # request id -> deadline (epoch ms)
        self.stopped = asyncio.Event()  # for any reason; `superseded` says whether it was that
        self.superseded = False
        self._loop = asyncio.get_running_loop()

    def supersede(self):
        self.superseded = True
        # Thread-safe: the newer connection may be served by another event loop.
        self._loop.call_soon_threadsafe(self.stopped.set)

    async def _owner(self) -> bool:
        current = await client().get(LIVE.format(self.box_id))
        return current is None or current.decode() == self.conn_id

    async def _admit(self, raw: bytes) -> dict | None:
        req = json.loads(raw)
        rid, left = str(req.get('id') or ''), int(req.get('deadline') or 0) - _now_ms()
        if not _ID.match(rid):
            return None
        if left <= 0:
            log.info('box=%s dropped %s op=%s: past its deadline', self.box_id, rid, req.get('op'))
            return None
        now = _now_ms()
        self.inflight = {k: d for k, d in self.inflight.items() if d > now}
        if len(self.inflight) >= CAP:
            await _push(
                rid,
                _error(
                    'busy',
                    f'The worker is already answering {CAP} requests; try again in a moment.',
                ),
            )
            return None
        self.inflight[rid] = now + left
        args = req.get('args') or {}
        return {'t': 'req', 'id': rid, 'op': req.get('op'), 'args': args, 'deadline_ms': left}

    async def take(self, hold_s: float) -> list[dict]:
        """Wait up to `hold_s` for one request, then drain what else is queued, up to CAP."""
        r, key = client(), REQ.format(self.box_id)
        if self.stopped.is_set():
            return []
        got = await r.blpop([key], timeout=hold_s)
        if got is None:
            return []
        raws = [got[1], *((await r.lpop(key, CAP - 1)) or [])]
        if self.stopped.is_set() or not await self._owner():
            # Stopped or superseded while waiting: these belong to whoever holds the box next,
            # in order. Never popped-and-dropped.
            await r.lpush(key, *reversed(raws))
            if not self.stopped.is_set():
                self.supersede()
            return []
        return [f for f in [await self._admit(raw) for raw in raws] if f]

    async def reply(self, frame: dict):
        """Only for a request THIS connection was handed: a box cannot answer, or forge an
        answer to, anyone else's."""
        rid = str(frame.get('id') or '')
        if self.inflight.pop(rid, None) is None:
            log.info('box=%s answered %s, which it was not holding; dropped', self.box_id, rid)
            return
        body = {'ok': bool(frame.get('ok'))}
        body.update({'data': frame.get('data')} if body['ok'] else {'error': frame.get('error')})
        await _push(rid, body)

    async def refresh(self) -> bool:
        """Keep the live key, unless another connection now owns it (superseded)."""
        r, key = client(), LIVE.format(self.box_id)
        current = await r.get(key)
        if current is not None and current.decode() != self.conn_id:
            return False
        await r.set(key, self.conn_id, ex=LIVE_TTL_S)
        return True


async def attach(box_id: int, kind: str) -> Holder:
    holder = Holder(box_id, kind)
    old = _live.get(box_id)
    _live[box_id] = holder
    await client().set(LIVE.format(box_id), holder.conn_id, ex=LIVE_TTL_S)
    if old is not None:
        log.info('box=%s reconnected; the older %s connection is superseded', box_id, old.kind)
        old.supersede()
        await detach(old)
    return holder


def current(box_id: int) -> Holder | None:
    return _live.get(box_id)


async def detach(holder: Holder):
    """The connection is gone. Anything it was handed and never answered fails NOW with
    `offline` instead of leaving its caller to time out. The live key is left to expire:
    a box that reconnects within LIVE_TTL_S picks its queued requests back up."""
    if _live.get(holder.box_id) is holder:
        del _live[holder.box_id]
    pending, holder.inflight = holder.inflight, {}
    for rid in pending:
        await _push(rid, _error('offline', 'The worker disconnected before answering.'))
