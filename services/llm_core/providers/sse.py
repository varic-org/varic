"""A model server's answer read AS IT IS WRITTEN (server-sent events), for both wires.

WHY: a reply posted whole arrives only when the model has finished, and every proxy between
here and a user's server times out a request that has sent nothing yet — Cloudflare at 100 s
(a 524), our own nginx at 120 s. A thinking model on a 9k-token prompt took longer than that
before its first byte (2026-10-20, Qwen3.6-35B-A3B on MLX behind a Cloudflare Tunnel), so the
proxy, not the model, ended the answer. Streamed, bytes flow the whole time.

Three clocks instead of one: the caller's `timeout` is the CEILING for the whole call; once
the answer has started, `IDLE_S` without a byte means it has stalled; and the Stop a caller
set with `stop_on` is heard within `TICK_S`, whatever the server is doing. The socket is read
on a daemon thread so none of the three waits on a blocked read.

The events are assembled (by each wire's `assemble`) into the SAME body the whole-reply parser
reads, so every result a streamed call returns is the one a whole POST would have.

`credentials_core.bounded_sse` is the checks' reader and stays theirs: it collects a capped
event list under the probe's pin, and `credentials_core` imports `llm_core`, not the reverse.
"""

import codecs
import contextvars
import json
import queue
import threading
import time
from contextlib import contextmanager

from .base import (
    Blip,
    VendorRefused,
    _json_body,
    _reached,
    _refusal_class,
    _refuse_http,
    _who,
    _words,
    remember_server,
    transient,
    unreachable,
)

#: Seconds without a byte, once the answer has started, before it counts as stalled. Our own
#: nginx cuts a quiet stream at 120 s, so a server quieter than this would not have made it.
IDLE_S = 120.0
#: How often the waiting side looks at the clocks and the Stop.
TICK_S = 0.25

WENT_QUIET = (
    '{who} sent nothing for {n} s in the middle of its answer, so Varic hung up — check it '
    'is still running, and its log for a stall.'
)
TOO_LONG = (
    '{who} was still answering after {n} s, the most one call gets — ask a shorter question, '
    'or turn its thinking down.'
)
CUT_SHORT = (
    '{who} stopped sending before its answer was finished — check that server’s own log for '
    'the reason.'
)
BROKE_OFF = '{who} broke off its answer with an error: {detail}'
STOPPED = 'Stopped.'


class StreamStopped(VendorRefused):
    """The caller's Stop was heard mid-answer; the connection was hung up."""

    #: What the answer had counted when it was left, shaped like the reply it would have
    #: been (`.usage`); None when nothing was reported.
    spent = None


_STOP = contextvars.ContextVar('llm_stream_stop', default=None)


@contextmanager
def stop_on(event):
    """Calls in this block hang up the moment `event` (a `threading.Event`, or None) is set."""
    token = _STOP.set(event)
    try:
        yield
    finally:
        _STOP.reset(token)


def stop_event():
    """The Stop the calls here listen for, or None."""
    return _STOP.get()


def check_stop(provider):
    """Leave with `StreamStopped` when the caller's Stop is set: asked between calls."""
    stop = _STOP.get()
    if stop is not None and stop.is_set():
        raise StreamStopped(provider, STOPPED)


def cut_short(provider):
    return Blip(provider, CUT_SHORT.format(who=_who(provider)))


def broke_off(provider, error):
    """A `Blip` unless the error names a class a resend meets again (a dead key, no credit)
    or a status that is not a brief overload."""
    error = error if isinstance(error, dict) else {'message': str(error)}
    detail = _words(None, error) or 'no reason given'
    code = error.get('code')
    code = int(code) if str(code).isdigit() else None
    kind = _refusal_class(code, error)
    blip = transient(code, kind) or (code is None and not kind)
    return (Blip if blip else VendorRefused)(
        provider, BROKE_OFF.format(who=_who(provider), detail=detail)
    )


def answer(
    provider,
    url,
    headers,
    payload,
    timeout,
    transport,
    assemble,
    *,
    stream=None,
    forced_shape=False,
):
    """The reply body the whole-answer parsers read.

    `stream` None posts once and reads the reply whole. Otherwise it is the host this call
    streams for: `stream: true` is sent and the events go through `assemble(provider, events)`.
    A server that ignores the flag and answers plain JSON is answered from that JSON, and the
    host is remembered (`streams=False`) so it is not asked to stream again in this process."""
    if not stream:
        resp = _reached(provider, url, headers, payload, timeout, transport)
        if resp.status_code != 200:
            raise _refuse_http(provider, resp, forced_shape=forced_shape)
        return _json_body(provider, resp)
    pipe = _Pipe(provider, timeout)
    threading.Thread(
        target=_pump,
        args=(pipe, url, headers, {**payload, 'stream': True}, timeout, transport),
        daemon=True,
        name='model-stream',
    ).start()
    try:
        kind, item = pipe.take()
        if kind == 'whole':
            if item.status_code != 200:
                raise _refuse_http(provider, item, forced_shape=forced_shape)
            text = item.text.lstrip()
            if text.startswith(('data:', 'event:')):  # a stream without its content-type
                return assemble(provider, _parsed(text.split('\n')))
            body = _json_body(provider, item)
            remember_server(stream, streams=False)
            return body
        return assemble(provider, _events(pipe))
    finally:
        pipe.hung_up.set()


class _Pipe:
    def __init__(self, provider, timeout):
        self.provider, self.timeout = provider, timeout
        self.out = queue.Queue()
        self.hung_up = threading.Event()
        self.stop = _STOP.get()
        self.deadline = time.monotonic() + timeout
        # When body bytes last arrived. None until the first: a model reading a long prompt is
        # silent, headers sent or not, and only the ceiling bounds that wait.
        self.heard = None

    def take(self):
        """The pump's next `(kind, item)`, or the refusal one of the three clocks owes."""
        who = _who(self.provider)
        while True:
            if self.stop is not None and self.stop.is_set():
                raise StreamStopped(self.provider, STOPPED)
            now = time.monotonic()
            if now >= self.deadline:
                raise VendorRefused(self.provider, TOO_LONG.format(who=who, n=round(self.timeout)))
            if self.heard is not None and now - self.heard >= IDLE_S:
                # One resend: a stall costs IDLE_S to notice, so a second would hold the
                # caller for minutes on a server that may simply be down.
                said = WENT_QUIET.format(who=who, n=round(IDLE_S))
                raise Blip(self.provider, said, retries=1)
            try:
                kind, item = self.out.get(timeout=TICK_S)
            except queue.Empty:
                continue
            if kind == 'error':
                import httpx

                if isinstance(item, (httpx.HTTPError, httpx.InvalidURL)):
                    raise unreachable(self.provider, item) from item
                raise item
            if kind == 'bytes':
                self.heard = time.monotonic()
            return kind, item


def _pump(pipe, url, headers, payload, timeout, transport):
    """The socket side: `head`, then `bytes`… and `end` — or one `whole` reply that is not an
    event stream (an error, or a server that ignored the flag) — or the `error` it raised.
    The read timeout is only a backstop: the waiting side owns the clocks."""
    import httpx

    out = pipe.out
    try:
        limits = httpx.Timeout(timeout, connect=min(timeout, 15.0))
        with httpx.Client(transport=transport, timeout=limits) as client:
            with client.stream('POST', url, headers=headers, json=payload) as resp:
                kind = resp.headers.get('content-type', '').split(';')[0].strip()
                if resp.status_code != 200 or kind != 'text/event-stream':
                    resp.read()
                    out.put(('whole', resp))
                    return
                out.put(('head', None))
                for chunk in resp.iter_bytes():
                    if pipe.hung_up.is_set():
                        return
                    out.put(('bytes', chunk))
        out.put(('end', None))
    except BaseException as exc:  # noqa: BLE001 -- handed to the waiting thread to raise
        out.put(('error', exc))


_DONE = object()


def _event(line):
    """One SSE line → its `data:` JSON, `_DONE` for `[DONE]`, None for anything else (an
    `event:` name, a `:` keepalive comment, a blank separator)."""
    line = line.rstrip('\r')
    if not line.startswith('data:'):
        return None
    data = line[5:].strip()
    if data == '[DONE]':
        return _DONE
    try:
        event = json.loads(data)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def _parsed(lines):
    for line in lines:
        event = _event(line)
        if event is _DONE:
            return
        if event is not None:
            yield event


def _events(pipe):
    decode = codecs.getincrementaldecoder('utf-8')('replace').decode
    pending = ''
    while True:
        kind, item = pipe.take()
        if kind == 'end':
            yield from _parsed([pending + decode(b'', final=True)])
            return
        if kind != 'bytes':
            continue
        pending += decode(item)
        *lines, pending = pending.split('\n')
        for line in lines:
            event = _event(line)
            if event is _DONE:
                return
            if event is not None:
                yield event
