"""The hosted transport: one request on the box's Redis list, one blocking pop for its answer.

Reads the client and the key names through `box_rpc`, late-bound: a test that sets
`box_rpc._client` must be the client this module uses.
"""

from __future__ import annotations

import json
import time
import uuid

from .. import box_rpc


def is_online(box_id: int) -> bool:
    """True while boxlink holds a live channel for this box."""
    return bool(box_rpc._redis().exists(box_rpc.LIVE.format(box_id)))


def call(box_id: int, op: str, args: dict, timeout: float) -> dict:
    r = box_rpc._redis()
    if not r.exists(box_rpc.LIVE.format(box_id)):
        raise box_rpc.BoxOffline('The worker is not connected to Varic right now.')
    rid = uuid.uuid4().hex
    req = box_rpc.REQ.format(box_id)
    deadline_ms = int((time.time() + timeout) * 1000)
    r.rpush(req, json.dumps({'id': rid, 'op': op, 'args': args, 'deadline': deadline_ms}))
    r.expire(req, box_rpc.RES_TTL_S)
    got = r.blpop([box_rpc.RES.format(rid)], timeout=timeout + box_rpc.SLACK_S)
    if got is None:
        raise box_rpc.BoxTimeout(f'The worker did not answer within {timeout:g}s.')
    return json.loads(got[1])
