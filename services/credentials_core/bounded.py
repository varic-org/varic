"""Every byte and every second this package spends on a server it does not control.

The `endpoint` kind is the one credential whose far end is NOT a vendor: it is whatever
host the user typed, and after the cloud plane learned to store one it is varic's own
backend making the call. Until this module existed the probe had per-operation timeouts and
nothing else — no byte cap and no total deadline — so a server that answered 200 and then
streamed forever pinned a worker and grew a bytes object until the box gave up. Neither an
attack nor a rarity: a misconfigured proxy answering a log tail does it by accident.

A LEAF (the rulebook's rule for anything two or more siblings need): it imports nothing else
from this package, so `serverprobe` and `modelcaps` share ONE clock and ONE cap instead of
two copies that drift. httpx is imported lazily, the same way the rest of the package does
it, so importing `credentials_core` still costs no transport on a plane that never validates.

WHAT THE CALLER GETS BACK is `(status, body_bytes)` — never an httpx response. Nothing above
may be tempted to read a header, follow a redirect or re-read the stream, and nothing below
may hand a body to a caller that has not decided how many bytes of it it is willing to hold.
"""

import contextlib
import contextvars
import json
import time
from urllib.parse import urlsplit, urlunsplit

#: Far beyond any model listing this family serves — a 200-model Ollama answers in ~20 KB —
#: and small enough that holding it costs nothing. The point is that a ceiling EXISTS: the
#: body is written by a machine we do not run.
MAX_BODY_BYTES = 1_000_000

#: Per-operation bounds. Connect is short because every server in this family is on the same
#: machine or the same LAN; read is longer because the wire check below can land on a cold
#: model that has to be loaded into memory first (a 7B took 4.1s on the reference Ollama).
CONNECT_S = 5
READ_S = 10


class TooLarge(Exception):
    """The far end sent more than we agreed to hold. Never carries the bytes."""


class OutOfTime(Exception):
    """The WHOLE conversation's budget is spent — not this one read's timeout.

    Its own class because the two have different sentences: one read timing out is a slow
    server and says so, while a spent budget means the caller stops asking entirely.
    """


def deadline(seconds):
    """A wall-clock budget as a monotonic instant, to be threaded through every call."""
    return time.monotonic() + seconds


#: `(hostname, ip)` for the run in progress, or None. A minutes-long check run on the cloud
#: plane resolves its host ONCE (`urlguard.judge`) and dials that address for every request,
#: so a DNS answer that changes mid-run cannot point a later request at an internal address.
#: A ContextVar so `serverprobe`, `compat` and `modelcaps` inherit it with no new argument.
_PIN = contextvars.ContextVar('credentials_core_bounded_pin', default=None)


@contextlib.contextmanager
def pinned(host, ip):
    token = _PIN.set((host, ip))
    try:
        yield
    finally:
        _PIN.reset(token)


#: True while a CLOUD-kind run is in progress: its clients ignore any environment proxy.
_CLOUD = contextvars.ContextVar('credentials_core_bounded_cloud', default=False)


@contextlib.contextmanager
def cloud():
    """A cloud-plane run: no `HTTP(S)_PROXY` from the environment, which would carry the
    request somewhere the guard never judged, around the pin. A LOCAL run keeps the env
    proxy, the way the chat path does — a laptop behind a corporate proxy reaches its
    server through it."""
    token = _CLOUD.set(True)
    try:
        yield
    finally:
        _CLOUD.reset(token)


def dial(url, headers):
    """`(url, headers, extensions)` as the request goes out: under a pin, the host is swapped
    for the judged address, `Host` keeps the name and TLS verifies (and sends SNI for) the
    name, not the IP. Unpinned, or a different host, it is the request as given."""
    pin = _PIN.get()
    parts = urlsplit(url)
    if pin is None or parts.hostname != pin[0]:
        return url, headers, {}
    host, ip = pin
    literal = f'[{ip}]' if ':' in ip else ip
    netloc = literal + (f':{parts.port}' if parts.port else '')
    return (
        urlunsplit(parts._replace(netloc=netloc)),
        {**headers, 'Host': parts.netloc},
        {'sni_hostname': host},
    )


def client(timeout):
    """Every client this package opens: no redirects, and on a cloud run no environment
    proxy (`cloud()`)."""
    import httpx

    c = httpx.Client(timeout=timeout, follow_redirects=False, trust_env=not _CLOUD.get())
    hook, count = _ON_CLIENT.get(), _COUNT.get()
    if hook is not None:
        hook(c)
    if count is not None:
        count.append(1)
    return c


def get(url, headers, until, meta=None):
    return _request('GET', url, headers, None, until, meta)


def post(url, headers, payload, until, meta=None):
    return _request('POST', url, headers, payload, until, meta)


#: A list a run counts its requests in (G6: every request, listing and capability GETs
#: included): each client opened in its context is one request.
_COUNT = contextvars.ContextVar('credentials_core_bounded_count', default=None)


@contextlib.contextmanager
def counting(into):
    token = _COUNT.set(into)
    try:
        yield
    finally:
        _COUNT.reset(token)


#: Set by a watcher (`checks.context.Ctx._watched`): every client opened in its context is
#: handed to it, so it can close one — the one way to end a read that is waiting on a silent
#: server (Stop). Covers the connect stage's calls too, with no new argument anywhere.
_ON_CLIENT = contextvars.ContextVar('credentials_core_bounded_on_client', default=None)


def loads(body):
    """`body` as JSON, or None when it is not JSON at all.

    Here rather than at each call site because every body this module returns comes from a
    server the user named: a login page, a proxy's HTML error, a truncated stream. "Not
    JSON" is an ordinary answer to be handled, not an exception to be raised.
    """
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None


def timeouts(left, read):
    import httpx

    return httpx.Timeout(
        connect=min(CONNECT_S, left), read=read, write=min(READ_S, left), pool=min(CONNECT_S, left)
    )


def _request(method, url, headers, payload, until, meta=None):
    """One bounded request. Raises `TooLarge`/`OutOfTime`, or whatever httpx raises.

    STREAMED rather than read whole, because `httpx.get` decides how much to hold before
    this code sees a single byte — the cap has to be enforced while the body arrives or it
    is not a cap. The deadline is re-checked between chunks for the same reason: a server
    that sends one byte per second resets the READ timeout forever and would otherwise never
    time out at all.

    Follows NO redirects: `urlguard.refuse` judged ONE address, and a 302 is a second
    address nobody judged (a cloud probe pointed at `Location: http://169.254.169.254/` is
    the whole reason the endpoint kind has a guard).
    """
    left = until - time.monotonic()
    if left <= 0:
        raise OutOfTime()
    # A READ on an inference call gets the WHOLE remaining clock, not READ_S: a cold model
    # takes ~10 s to load and a thinking model writes nothing until it has thought, so the
    # per-read cap turned the one model the plan is about into "unknown" while the clock
    # still had 200 s to give (measured 2026-09-18, qwen3:8b). The conversation clock is
    # the bound that matters; READ_S stays for the metadata GETs, where silence IS the answer.
    read = left if method == 'POST' else min(READ_S, left)
    timeout = timeouts(left, read)
    url, headers, extensions = dial(url, headers)
    kwargs = {'headers': headers, 'extensions': extensions}
    if payload is not None:
        kwargs['json'] = payload
    with client(timeout) as c:
        with c.stream(method, url, **kwargs) as resp:
            if meta is not None:
                # The two headers anything above may learn: the type (a non-reply is described
                # as "{n} bytes, {type}", never shown) and Retry-After (E2).
                meta['content_type'] = resp.headers.get('content-type', '').split(';')[0][:60]
                meta['retry_after'] = resp.headers.get('retry-after', '')[:20]
            body = bytearray()
            for chunk in resp.iter_bytes():
                body += chunk
                if len(body) > MAX_BODY_BYTES:
                    raise TooLarge()
                if time.monotonic() > until:
                    raise OutOfTime()
            return resp.status_code, bytes(body)
