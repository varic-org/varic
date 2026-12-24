"""One MCP server, spoken to through the official `mcp` SDK (OWNED_MCP_CLIENT §D1).

ASYNC, and the only module that names the SDK. `McpSession` opens the transport the
resolver chose (`streamable_http_client` or the legacy `sse_client`) with the row's whole
header map — or, for a server Varic runs itself, the `launch` the hosted registry built
(`mcp_stdio.py`) — enters a `ClientSession`, initialises, lists tools across every page and
calls them under a per-call timeout. Its imports of `mcp.client.*` are LAZY, inside
functions, the `base._post` pattern: the client side of the SDK pulls `starlette` and
`uvicorn` into `sys.modules` transitively, and the purity gate is an AST check on OUR
source, so a module-level import would be the only way to fail it.

WHY THE SESSION LIVES IN ITS OWN TASK. The SDK's transports are anyio task groups, and an
anyio cancel scope must be exited by the task that entered it. A facade that enters the
contexts in one `run()` and exits them in another would crash on close. So `open()`
spawns one holder task that enters every context, initialises, and then waits for
`close()`; every other coroutine here only borrows the session it holds.

WHY EVERY REQUEST RACES A "DEAD" EVENT AND PINGS WHILE IT WAITS. Verified against
`infra/scripts/mcp_test_server.py`: when the server closes the connection BETWEEN calls
the SDK's transport group dies at once (an `ExceptionGroup` wrapping `RemoteProtocolError`)
but a request already in flight is never told; and when the server is killed DURING a
call the SDK swallows the stream's EOF and retries silently, so nothing dies at all and
the call would burn its whole timeout and read as "timed out". The holder task records
the reason and sets the event; `_request` waits in slices and sends a `ping` between
them, so a dead server is found within one probe interval and the drop lands on THAT
call, with *could not be reached*, well before the per-call timeout.

Errors map to SENTENCES, never tracebacks: a 401/403 is *the credential*, a refused or
closed connection is *could not be reached (…)*, a slow answer is *did not answer
within N s*, a missing SDK is *the mcp package is not installed*.
"""

import asyncio
import functools
import json
import logging
import re
import threading
from contextlib import AsyncExitStack

try:
    BaseExceptionGroup  # noqa: B018
except NameError:  # Python 3.10, a worker box's interpreter
    from exceptiongroup import BaseExceptionGroup

#: The handshake ceiling (§4): connect within 10 s, `initialize` + `tools/list` answered
#: within 20 s, or the server is not offered.
HANDSHAKE_CONNECT = 10.0
HANDSHAKE_SECONDS = 20.0

#: The httpx read timeout. Deliberately LONGER than any per-call timeout: the per-call
#: ceiling is enforced by `_request`, and an httpx read timeout firing first would turn
#: every slow tool into a transport failure that reads as a dead server.
READ_SECONDS = 300.0

#: While a request is in flight, ping the server this often; a ping unanswered for
#: `PROBE_SECONDS` means it stopped answering.
PROBE_INTERVAL = 5.0
PROBE_SECONDS = 3.0

#: Every request varic makes to an MCP server or its sign-in server says who it is. Cloudflare
#: in front of mcp.sentry.dev refuses `Python-urllib/3.x` with a 403; a named client passes.
USER_AGENT = 'varic (+https://varic.ai)'

#: A 401 whose challenge names protected-resource metadata (RFC 9728) is a server that wants
#: a sign-in (MCP authorization), not a pasted token that went bad.
NEEDS_SIGN_IN = 'it needs a sign-in — connect it in Integrations'


class SourceDown(Exception):
    """The server is gone, or never answered: `str()` is the drop reason."""


class SourceLimited(SourceDown):
    """The server answered 429: it asks us to slow down, it is not gone. `retry_after` is the
    seconds its `Retry-After` named, or None."""

    def __init__(self, reason, retry_after=None):
        self.retry_after = retry_after
        super().__init__(reason)


def _limited(exc, credentialed=False):
    """`SourceLimited` when `exc` is a 429, else None. Its sentence is `describe`'s."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    import httpx

    if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code != 429:
        return None
    wait = str(exc.response.headers.get('Retry-After') or '').strip()
    return SourceLimited(describe(exc, credentialed), int(wait) if wait.isdecimal() else None)


class SourceTimeout(Exception):
    """One call did not answer in time. Not a drop by itself — three in a row is."""

    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__(f'timed out after {seconds:g}s')


def describe(exc, credentialed=False):
    """The reason sentence for a transport or protocol failure. Never raises. `credentialed`:
    the request carried a stored credential, so a 401 is that credential refused even when
    the server also offers a sign-in."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    if isinstance(exc, SourceDown):
        return str(exc)
    import httpx  # lazy: llm_core imports clean on hosts that never dial a source

    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        challenge = exc.response.headers.get('WWW-Authenticate', '')
        if code == 401 and not credentialed and 'resource_metadata=' in challenge:
            return NEEDS_SIGN_IN
        if code in (401, 403):
            return f'rejected the stored credential ({code})'
        return f'answered HTTP {code}'
    if isinstance(exc, httpx.ConnectError):
        return 'could not be reached (connection refused)'
    if isinstance(exc, httpx.TimeoutException):
        return 'could not be reached (timed out)'
    if isinstance(exc, httpx.TransportError):
        return 'could not be reached (connection closed)'
    if isinstance(exc, asyncio.CancelledError):
        return 'closed'
    try:
        from mcp.shared.exceptions import McpError
    except ImportError:  # pragma: no cover — open() refuses first; belt and braces
        McpError = ()
    if McpError and isinstance(exc, McpError):
        return f'refused the handshake: {exc.error.message}'
    return f'failed: {type(exc).__name__}: {str(exc)[:120]}'


def flatten_content(result):
    """A `CallToolResult` as ONE STRING — a tool result is a string on every wire.

    Text blocks are joined; anything else becomes one marked line, named rather than
    dropped, because a model told nothing about an image it asked for will conclude the
    tool returned nothing."""
    parts = []
    for block in result.content or []:
        kind = getattr(block, 'type', '')
        if kind == 'text':
            parts.append(block.text)
        elif kind == 'image':
            parts.append(f'[image {block.mimeType}, {len(block.data)} base64 chars]')
        elif kind == 'audio':
            parts.append(f'[audio {block.mimeType}]')
        elif kind == 'resource':
            text = getattr(block.resource, 'text', None)
            parts.append(text if text is not None else f'[resource {block.resource.uri}]')
        elif kind == 'resource_link':
            parts.append(f'[resource link {block.uri}]')
        else:
            parts.append(f'[{kind or "unknown"} block]')
    text = '\n'.join(parts)
    if not text and result.structuredContent:
        return json.dumps(result.structuredContent)
    return text


# ── the httpx log ─────────────────────────────────────────────────────────────
# httpx logs `HTTP Request: POST <full url> "..."` at INFO on every request, so a
# credential carried in a query string would reach the celery log on every call. One
# filter on the 'httpx' logger, installed while any session is open, redacts the query.

_QUERY = re.compile(r'\?[^\s"\']*')


class _RedactQuery(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(_redact(a) for a in record.args)
        if isinstance(record.msg, str) and '?' in record.msg:
            record.msg = _redact(record.msg)
        return True


def _redact(value):
    text = str(value)
    return _QUERY.sub('?[redacted]', text) if '?' in text else value


_FILTER = _RedactQuery()
_filter_lock = threading.Lock()
_open_sessions = 0
#: Every logger that prints a request URL: httpx, and the SDK's two transports, which
#: log the endpoint they connect to at DEBUG.
_URL_LOGGERS = ('httpx', 'mcp.client.streamable_http', 'mcp.client.sse')


def _filter_installed(delta):
    global _open_sessions
    with _filter_lock:
        was, _open_sessions = _open_sessions, _open_sessions + delta
        if was == 0 and _open_sessions > 0:
            for name in _URL_LOGGERS:
                logging.getLogger(name).addFilter(_FILTER)
        elif was > 0 and _open_sessions == 0:
            for name in _URL_LOGGERS:
                logging.getLogger(name).removeFilter(_FILTER)


def _default_client(headers=None, timeout=None, auth=None, pin=None):
    """Pinned (`(host, ip)`, a server dialling for someone else): every request goes to the
    judged address with TLS checked against the name, no redirect is followed, and no
    environment proxy carries it elsewhere."""
    import httpx

    headers = {'User-Agent': USER_AGENT, **(headers or {})}
    if pin is None:
        return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, follow_redirects=True)
    host, ip = pin

    async def to_pin(request):
        if request.url.host == host:
            request.url = request.url.copy_with(host=ip)
            request.extensions['sni_hostname'] = host

    return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, follow_redirects=False,
                             trust_env=False, event_hooks={'request': [to_pin]})  # fmt: skip


class McpSession:
    def __init__(
        self,
        name,
        url,
        auth=None,
        transport='http',
        timeouts=None,
        httpx_client_factory=None,
        pin=None,
        launch=None,
    ):
        self.name = name
        self.launch = launch
        self._tail = ''  # a launched child's redacted stderr tail, kept when it failed
        self.url = url
        self.transport = transport
        self.headers = dict((auth or {}).get('headers') or {})
        timeouts = timeouts or {}
        self.connect_timeout = timeouts.get('connect', HANDSHAKE_CONNECT)
        self.handshake_timeout = timeouts.get('handshake', HANDSHAKE_SECONDS)
        self.probe_interval = timeouts.get('probe_interval', PROBE_INTERVAL)
        self.probe_seconds = timeouts.get('probe', PROBE_SECONDS)
        self._factory = httpx_client_factory or functools.partial(_default_client, pin=pin)
        self._session = None
        self._task = None
        self._closed = None
        self._dead = None
        self._limit = None
        self._filtered = False
        self.dead_reason = ''
        #: What the server said about itself at `initialize`, or ''. The first line is a
        #: source's one-line description in the catalog (D-M5).
        self.instructions = ''

    # ── lifecycle ─────────────────────────────────────────────────────────────

    async def open(self):
        """Dial, initialise, or raise `SourceDown` with the reason."""
        try:
            import mcp.client.session  # noqa: F401 — eager, so a missing SDK is its own sentence
        except ImportError:
            raise SourceDown('the mcp package is not installed') from None
        loop = asyncio.get_running_loop()
        self._closed, self._dead = asyncio.Event(), asyncio.Event()
        _filter_installed(+1)
        self._filtered = True
        ready = loop.create_future()
        self._task = loop.create_task(self._hold(ready), name=f'mcp:{self.name}')
        done, _ = await asyncio.wait({ready}, timeout=self.handshake_timeout)
        if not done:
            ready.cancel()  # so the holder does not set a result nobody will read
            await self.close()
            raise SourceDown(f'did not answer within {self.handshake_timeout:g} s')
        try:
            ready.result()  # raises SourceDown when the handshake failed
        except SourceDown:
            await self.close()
            raise

    async def _hold(self, ready):
        try:
            import httpx
            from mcp.client.session import ClientSession

            timeout = httpx.Timeout(self.connect_timeout, read=READ_SECONDS)
            async with AsyncExitStack() as stack:
                if self.launch is not None:
                    from .mcp_stdio import open_child

                    streams = await open_child(stack, self.launch, self._keep_tail)
                elif self.transport == 'sse':
                    from mcp.client.sse import sse_client

                    def factory(**_ignored):
                        return self._factory(headers=self.headers or None, timeout=timeout)

                    streams = await stack.enter_async_context(
                        sse_client(self.url, httpx_client_factory=factory)
                    )
                else:
                    from mcp.client.streamable_http import streamable_http_client

                    client = await stack.enter_async_context(
                        self._factory(headers=self.headers or None, timeout=timeout)
                    )
                    streams = await stack.enter_async_context(
                        streamable_http_client(self.url, http_client=client)
                    )
                session = await stack.enter_async_context(ClientSession(streams[0], streams[1]))
                init = await session.initialize()
                self.instructions = getattr(init, 'instructions', '') or ''
                self._session = session
                ready.set_result(None)
                await self._closed.wait()
        except BaseException as exc:
            try:
                self.dead_reason = describe(exc, credentialed=bool(self.headers))
                self._limit = _limited(exc, credentialed=bool(self.headers))
                if self._tail:
                    self.dead_reason = f'{self.dead_reason} — it said: {self._tail}'
            except Exception:  # noqa: BLE001 — `ready` must resolve whatever happens
                self.dead_reason = f'failed: {type(exc).__name__}'
            self._dead.set()
            if not ready.done():
                ready.set_exception(self._down())
            if isinstance(exc, asyncio.CancelledError):
                raise

    def _keep_tail(self, text):
        self._tail = text

    async def close(self, bound=5.0):
        if self._task is not None:
            self._closed.set()
            done, _ = await asyncio.wait({self._task}, timeout=bound)
            if not done:
                self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
            self._session = None
        if self._filtered:
            # After the holder is gone: its exit sends the session-terminating DELETE,
            # which httpx logs too.
            self._filtered = False
            _filter_installed(-1)

    # ── requests ──────────────────────────────────────────────────────────────

    def _down(self):
        """Why the transport ended: a 429 stays `SourceLimited`, so it is never read as down."""
        return self._limit or SourceDown(self.dead_reason)

    def _live(self):
        if self._session is None or self._dead is None:
            raise SourceDown('closed')
        if self._dead.is_set():
            raise self._down()
        return self._session

    async def _race(self, task, seconds):
        """True when `task` finished within `seconds`; False on the dead event or the clock."""
        dead = asyncio.ensure_future(self._dead.wait())
        try:
            done, _ = await asyncio.wait(
                {task, dead}, timeout=seconds, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            dead.cancel()
        return task in done

    async def _alive(self):
        """Ping between wait slices. Any reply — a result or a JSON-RPC error — is life;
        silence for `probe_seconds` is a server that stopped answering."""
        if self._dead.is_set():
            return False
        ping = asyncio.ensure_future(self._session.send_ping())
        if await self._race(ping, self.probe_seconds):
            ping.exception()  # retrieve; an error reply is still an answer
            return True
        ping.cancel()
        await asyncio.gather(ping, return_exceptions=True)
        if not self._dead.is_set():
            self.dead_reason = 'could not be reached (stopped answering)'
            self._dead.set()
        return False

    async def _request(self, coro, timeout):
        task = asyncio.ensure_future(coro)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        try:
            while True:
                remaining = max(deadline - loop.time(), 0.0)
                if await self._race(task, min(self.probe_interval, remaining)):
                    return task.result()
                if self._dead.is_set() or not await self._alive():
                    raise self._down()
                if loop.time() >= deadline:
                    raise SourceTimeout(timeout)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def list_tools(self):
        """Every tool the server declares, canonical shape, following `nextCursor`."""
        tools, cursor = [], None
        while True:
            page = await self._request(self._live().list_tools(cursor), self.handshake_timeout)
            tools.extend(
                {
                    'name': t.name,
                    'description': t.description or '',
                    'input_schema': t.inputSchema,
                    # The server's OWN hints, exactly as it sent them ({} when it sent
                    # none, never an invented "safe"): only the server knows whether a
                    # tool writes, and a read-only chat refuses what it marks destructive.
                    'annotations': t.annotations.model_dump(exclude_none=True)
                    if t.annotations
                    else {},
                }
                for t in page.tools
            )
            cursor = page.nextCursor
            if not cursor:
                return tools

    async def call_tool(self, name, args, timeout):
        """`(text, is_error)`; raises `SourceTimeout` or `SourceDown` (`SourceLimited` for a
        429), nothing else."""
        from mcp.shared.exceptions import McpError

        try:
            result = await self._request(self._live().call_tool(name, args or {}), timeout)
        except McpError as exc:
            return f'{name} failed: {exc.error.message}', True
        text = flatten_content(result)
        if result.isError and not text:
            text = f'{name} failed (no detail given)'
        return text, bool(result.isError)
