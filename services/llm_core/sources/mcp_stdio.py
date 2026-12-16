"""A server Varic RUNS, spoken to over stdio — `McpSession(launch=…)`'s transport.

The launch is built by the HOSTED registry alone (`integrations.hosted.launch_for`), never
from a row's fields; this module only runs what it is handed. Its contract, duck-typed so
`llm_core` names no host: `start()` -> a spec with `command`, `args`, `env` (blocking: it
may check the database first, so it runs in a worker thread, and raising there drops the
source with `str(exc)` as its reason), `close()` (idempotent, any thread), and `note` /
`vet`, read by `build`.

THE SDK'S `stdio_client` passes the child only a short safe environment (HOME, PATH, …) plus
the launch's own, and on exit closes stdin, waits, then kills the process group. The child's
stderr goes to an unlinked 0600 temp file only this process reads; its tail joins a failure's
reason, REDACTED first (`redact`), so a connection string a server prints cannot reach a run.
"""

import asyncio
import re
import tempfile

from .mcp_sdk import SourceDown

TAIL_CHARS = 300

_USERINFO = re.compile(r'([a-z][a-z0-9+.-]*://)[^@/\s]*@', re.IGNORECASE)
_SECRET_QUERY = re.compile(r'((?:pass|password|pwd|secret|token)[a-z]*=)[^&\s"\']*', re.IGNORECASE)


def redact(text) -> str:
    return _SECRET_QUERY.sub(r'\1[redacted]', _USERINFO.sub(r'\1[redacted]@', str(text)))


async def open_child(stack, launch, keep_tail):
    """Start `launch` and enter its stdio transport on `stack`; returns the SDK's streams. On a
    failure that unwinds the stack, `keep_tail(text)` gets the child's redacted stderr tail."""
    from mcp.client.stdio import StdioServerParameters, stdio_client

    stack.callback(launch.close)  # last out: after the child is gone
    try:
        command, args, env = await asyncio.to_thread(_started, launch)
    except Exception as exc:  # noqa: BLE001 — the launch's refusal IS the drop reason
        raise SourceDown(str(exc)) from None
    errlog = tempfile.TemporaryFile('w+', encoding='utf-8', errors='replace')

    def done(exc_type, _exc, _tb):
        if exc_type is not None and not issubclass(exc_type, asyncio.CancelledError):
            keep_tail(_tail(errlog))
        errlog.close()
        return False

    stack.push(done)
    params = StdioServerParameters(command=command, args=list(args), env=dict(env))
    return await stack.enter_async_context(stdio_client(params, errlog=errlog))


def _started(launch):
    spec = launch.start()
    return spec.command, spec.args, spec.env


def _tail(errlog) -> str:
    errlog.flush()
    errlog.seek(0)
    lines = [line.strip() for line in errlog.read().splitlines() if line.strip()]
    return redact(' | '.join(lines))[-TAIL_CHARS:]
