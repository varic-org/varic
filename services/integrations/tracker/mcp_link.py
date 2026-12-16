"""One MCP session for a tracker's operations: dialled, called by tool NAME, closed.

Deterministic — no model picks a tool. An operation names the tool (or the names a vendor has
shipped it under, newest first) and `call` uses the first one the server lists; a tool the
server holds back unless asked by address is reached on a `widened` session. Arguments the
tool's own input schema does not declare are dropped, so a vendor narrowing a schema costs a
field, not the call. Every failure is a `TrackerError`.
"""

import json

from .base import TrackerError

TIMEOUT = 20.0


class McpLink:
    def __init__(self, source: dict, timeout: float = TIMEOUT, scope: str = ''):
        """`timeout` bounds every call, the handshake included; `scope` is the workspace's
        (a tracker may need it to pick between sites)."""
        self.source = source
        self.timeout = timeout
        self.scope = scope
        self._loop = self._sync = None
        self._tools: dict = {}
        self._wide = None

    def __enter__(self):
        from llm_core.sources.loop_thread import LoopThread, SyncSession
        from llm_core.sources.mcp_sdk import McpSession

        s = self.source
        self._loop = LoopThread(name='tracker-mcp')
        session = McpSession(
            s['name'], s['url'], auth=s.get('auth'), transport=s.get('transport') or 'http'
        )
        self._sync = SyncSession(session, self._loop, handshake=self.timeout)
        try:
            self._sync.open()
            self._tools = {t['name']: t for t in self._sync.tools()}
        except Exception as exc:  # noqa: BLE001 — SourceDown, a timeout: one sentence
            self.__exit__(None, None, None)
            raise TrackerError(f'{s["name"]} could not be reached ({exc}).') from None
        return self

    def __exit__(self, *exc):
        if isinstance(self._wide, McpLink):
            self._wide.__exit__(None, None, None)
        self._wide = None
        if self._sync is not None:
            self._sync.close()
        if self._loop is not None:
            self._loop.close()
        self._sync = self._loop = None
        return False

    def tools(self) -> dict:
        return self._tools

    def widened(self, query: str) -> 'McpLink':
        """The same sign-in on this server's address plus `query`, opened once and closed with
        this link. A failure to open is remembered: one try per link."""
        if self._wide is None:
            url = self.source['url']
            source = {**self.source, 'url': f'{url}{"&" if "?" in url else "?"}{query}'}
            try:
                self._wide = McpLink(source, self.timeout, self.scope).__enter__()
            except TrackerError as exc:
                self._wide = exc
        if isinstance(self._wide, TrackerError):
            raise self._wide
        return self._wide

    def call(self, names: tuple, args: dict, must: tuple = ()):
        return call(self, names, args, must)


def pick(tools: dict, names: tuple, args: dict) -> tuple[str, dict]:
    name = next((n for n in names if n in tools), None)
    if name is None:
        raise TrackerError(f'This server has no {names[0]} tool.')
    props = (tools[name].get('input_schema') or {}).get('properties')
    return name, ({k: v for k, v in args.items() if k in props} if props else dict(args))


def parse(text: str):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def call(link, names, args, must=()):
    """`must`: arguments the call means nothing without — a server that no longer declares one
    is refused rather than called without it."""
    name, args = pick(link.tools(), names, args)
    lost = [k for k in must if k not in args]
    if lost:
        raise TrackerError(f'This server’s {name} tool takes no {lost[0]}.')
    try:
        text, failed = link._sync.call(name, args, link.timeout)
    except Exception as exc:  # noqa: BLE001 — SourceDown / SourceTimeout
        raise TrackerError(f'{name} did not answer ({exc}).') from None
    out = parse(text)
    # Some servers report a refused call in the body (`{"error": true, "message": …}`) and
    # leave the MCP error flag unset.
    if not failed and isinstance(out, dict) and out.get('error') is True:
        failed, text = True, out.get('message') or text
    if failed:
        raise TrackerError(str(text)[:300])
    return out
