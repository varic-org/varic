"""Ask a box a question from sync code (gunicorn, celery) and wait for its answer.

`call(box, op, args, timeout)` hands one request to the transport `BOX_RPC_TRANSPORT` names
(`devtools/box_transport/`) and returns what the box said:

  * `redis` (hosted) -- the request goes on the box's Redis list and the caller blocks on a
    reply list of its own. boxlink (`services/backend/boxlink/`) holds the box's socket, pops
    the request, forwards it, and pushes the box's answer back. Lists, not pub/sub: a request
    made while the box is reconnecting waits for it instead of vanishing, and one past its
    deadline is dropped by boxlink rather than executed late.
  * `inproc` (desktop) -- the box is this computer: the agent's executor runs in this
    process against the folder the project was created from, read-only.

Returns the box's reply as-is -- `{'ok': True, 'data': ...}` or `{'ok': False, 'error':
{'code', 'msg'}}` (a jail refusal is an answer, not an exception). Raises only when there is
no answer to hand back: `BoxOffline`, `BoxTimeout`, `BoxBusy`, each carrying a sentence.

Every call logs `op, box, project, ms, outcome` -- the numbers that decide how chat relays
tool calls (PR12).

The Redis client and the key names stay HERE: tests set `box_rpc._client`, and boxlink imports
the names from this module.
"""

from __future__ import annotations

import logging
import time
from importlib import import_module

import redis
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

log = logging.getLogger('varic.box_rpc')

REQ = 'boxrpc:req:{}'
RES = 'boxrpc:res:{}'
LIVE = 'box:{}:live'
LIVE_TTL_S = 45
RES_TTL_S = 60
#: Transport slack on top of the op's own deadline, so the box's `timeout` answer (which it
#: sends AT the deadline) arrives instead of racing our own give-up.
SLACK_S = 1.0

_client = None


class BoxError(RuntimeError):
    outcome = 'error'


class BoxOffline(BoxError):
    outcome = 'offline'


class BoxTimeout(BoxError):
    outcome = 'timeout'


class BoxBusy(BoxError):
    outcome = 'busy'


def _redis():
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.REDIS_URL)
    return _client


def _id(box) -> int:
    return int(getattr(box, 'pk', box))


def _transport():
    name = settings.BOX_RPC_TRANSPORT
    if name not in ('redis', 'inproc'):
        raise ImproperlyConfigured(f'BOX_RPC_TRANSPORT is redis or inproc, not {name!r}.')
    return import_module(f'{__package__}.box_transport.{name}')


def is_online(box) -> bool:
    """True while the box can answer a question now. NOT `last_seen_at`: a box can poll for
    work over HTTPS and still have no channel to answer questions on."""
    return _transport().is_online(_id(box))


def call(box, op: str, args: dict, timeout: float = 8.0) -> dict:
    box_id, started, outcome = _id(box), time.monotonic(), 'error'
    try:
        reply = _transport().call(box_id, op, args, timeout)
        error = reply.get('error') or {}
        if not reply.get('ok') and error.get('code') == 'busy':
            raise BoxBusy(error.get('msg') or 'The worker is busy.')
        if not reply.get('ok') and error.get('code') == 'offline':
            raise BoxOffline(error.get('msg') or 'The worker disconnected before answering.')
        outcome = 'ok' if reply.get('ok') else str(error.get('code') or 'failed')
        return reply
    except BoxError as exc:
        outcome = exc.outcome
        raise
    finally:
        log.info(
            'box_rpc op=%s box=%s project=%s ms=%d outcome=%s',
            op,
            box_id,
            (args or {}).get('project_id', '-'),
            (time.monotonic() - started) * 1000,
            outcome,
        )
