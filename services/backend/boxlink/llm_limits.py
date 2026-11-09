"""The proxy's two brakes, both in Redis so every boxlink process shares them.

  * a token bucket per PROJECT (a member pass: per member in a workspace,
    `llm_tokens.bucket_key`) -- a runaway job cannot spend a project's quota in a burst;
  * a cap on open streams per TOKEN -- one job cannot hold every upstream connection. A member
    gets more, shared by all their live passes in a workspace: one serves that person's chat,
    agents and a ticket at once.

Either answers "wait this long" and the proxy says 429 with `retry-after`.
"""

from __future__ import annotations

import math
import time
import uuid

import redis.asyncio as aioredis
from django.conf import settings

BUCKET = 'llmproxy:bucket:{}'
STREAMS = 'llmproxy:streams:{}'

#: Requests a project may make in a burst, and how fast the bucket refills (per second).
BUCKET_SIZE = 60
REFILL_PER_S = 2.0
STREAMS_PER_TOKEN = 4
STREAMS_PER_MEMBER = 8
#: A crashed boxlink never gives its slot back; each open is forgotten this long after it
#: began, whatever the slot does since -- one entry per open, never a shared counter a later
#: call keeps alive.
STREAMS_TTL_S = 3600

# Atomic take-one. Returns 0 when admitted, else the ms until a token is available.
_TAKE = """
local cap, rate, now = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local s = redis.call('HMGET', KEYS[1], 't', 'ts')
local t, ts = tonumber(s[1]) or cap, tonumber(s[2]) or now
t = math.min(cap, t + math.max(0, now - ts) * rate)
local wait = 0
if t < 1 then wait = math.ceil((1 - t) / rate * 1000) else t = t - 1 end
redis.call('HSET', KEYS[1], 't', tostring(t), 'ts', tostring(now))
redis.call('EXPIRE', KEYS[1], 600)
return wait
"""

# Atomic open: forget the opens that expired, refuse at the cap, else hold this one until
# its own expiry. A sorted set of open ids scored by when each expires.
_OPEN = """
local now, ttl, cap = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= cap then return 0 end
redis.call('ZADD', KEYS[1], now + ttl, ARGV[4])
redis.call('EXPIRE', KEYS[1], ttl)
return 1
"""

_client = None


def client():
    global _client
    if _client is None:
        _client = aioredis.Redis.from_url(settings.REDIS_URL)
    return _client


async def take(bucket: str) -> int:
    """0 = go; else seconds to wait (rounded up, >= 1)."""
    wait_ms = await client().eval(
        _TAKE, 1, BUCKET.format(bucket), BUCKET_SIZE, REFILL_PER_S, time.time()
    )
    return math.ceil(int(wait_ms) / 1000) if wait_ms else 0


async def open_stream(slot, cap: int = STREAMS_PER_TOKEN) -> str | None:
    """The open's id, to give back to `close_stream`; None at the cap."""
    lease = uuid.uuid4().hex
    held = await client().eval(
        _OPEN, 1, STREAMS.format(slot), time.time(), STREAMS_TTL_S, cap, lease
    )
    return lease if int(held) else None


async def close_stream(slot, lease: str) -> None:
    await client().zrem(STREAMS.format(slot), lease)
