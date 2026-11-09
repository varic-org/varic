"""`bounded`'s streaming twin: one POST read as server-sent events, under the same rules.

The checks need what `bounded` deliberately never gives: the events as they arrive, when
the first one came, and the power to hang up early (the Stop check). So this is its own
leaf with the same invariants — one clock re-checked per chunk, a byte cap, no redirects,
no environment proxy, the run's pin — plus caps of its own on the event count and on one
line, so a server that never sends a newline cannot grow a line forever.

A body that is not an event stream (a 4xx JSON, an HTML page, a server that ignored
`stream: true`) comes back whole in `body`, capped like any other, for the caller to judge.
"""

import codecs
import json
import time
from typing import NamedTuple

from . import bounded

MAX_EVENTS = 4000
MAX_LINE = 64_000


class Streamed(NamedTuple):
    status: int
    #: Parsed `data:` payloads in order: a dict for JSON, the raw string otherwise (`[DONE]`).
    events: tuple
    #: Seconds from send to the first `data:` event; None when none came.
    first_s: float | None
    total_s: float
    #: The whole body when the answer was not an event stream; b'' when it was.
    body: bytes
    content_type: str
    #: True when we hung up on purpose (`stop_after`).
    stopped: bool
    #: The server's Retry-After on a non-stream answer (E2), or ''.
    retry_after: str = ''


def stream_post(url, headers, payload, until, *, stop_after=None):
    """One streamed POST. Raises `bounded.TooLarge` / `bounded.OutOfTime`, or httpx's own."""
    left = until - time.monotonic()
    if left <= 0:
        raise bounded.OutOfTime()
    url, headers, extensions = bounded.dial(url, headers)
    start = time.monotonic()
    events, first, size = [], None, 0
    with bounded.client(bounded.timeouts(left, left)) as c:
        with c.stream('POST', url, headers=headers, json=payload, extensions=extensions) as resp:
            kind = resp.headers.get('content-type', '').split(';')[0][:60]
            if resp.status_code != 200 or kind != 'text/event-stream':
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body += chunk
                    if len(body) > bounded.MAX_BODY_BYTES:
                        raise bounded.TooLarge()
                    if time.monotonic() > until:
                        raise bounded.OutOfTime()
                return Streamed(
                    resp.status_code, (), None, time.monotonic() - start, bytes(body), kind, False,
                    resp.headers.get('retry-after', '')[:20],
                )  # fmt: skip
            pending = ''
            decode = codecs.getincrementaldecoder('utf-8')('replace').decode
            for chunk in resp.iter_bytes():
                size += len(chunk)  # BYTES on the wire, the cap's unit (F18)
                if size > bounded.MAX_BODY_BYTES:
                    raise bounded.TooLarge()
                if time.monotonic() > until:
                    raise bounded.OutOfTime()
                pending += decode(chunk)
                *lines, pending = pending.split('\n')
                if len(pending) > MAX_LINE:
                    raise bounded.TooLarge()
                for line in lines:
                    if not line.startswith('data:'):
                        continue
                    data = line[5:].strip()
                    if first is None:
                        first = time.monotonic() - start
                    events.append(_parsed(data))
                    if len(events) > MAX_EVENTS:
                        raise bounded.TooLarge()
                    if stop_after is not None and len(events) >= stop_after:
                        return Streamed(
                            200, tuple(events), first, time.monotonic() - start, b'', kind, True
                        )
            return Streamed(200, tuple(events), first, time.monotonic() - start, b'', kind, False)


def _parsed(data):
    try:
        return json.loads(data)
    except ValueError:
        return data
