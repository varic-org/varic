#!/usr/bin/env python3
"""A real MCP server for proving the owned client on the wire (OWNED_MCP_CLIENT_PLAN §D9).

The SDK's own `FastMCP`, served over streamable HTTP by uvicorn — the same stack a vendor
would run — so a green run here is evidence about the wire and not about a fake. It is
deliberately small and deliberately hostile in the places the plan says the client must
survive:

    echo      — returns its input; the happy path
    slow      — sleeps `seconds` before answering; for the per-call timeout
    hostile   — an input schema carrying `$schema`, `additionalProperties`, `title`,
                `default`, `examples` and a nested `anyOf`, the keys Gemini 400s on (D6)
    nested    — what a real FastMCP server ships for a pydantic model argument: `$defs`
                with a `$ref` (self-referencing), a nullable list (`type: ['array',
                'null']`) and `exclusiveMinimum` — the three that took live runs
                28/30/31 down after the first denylist strip

Modes, each one a flag:

    --many                    ≥20 tools, for the CLI-deferral risk (D4) and pagination
    --die-after-init          answers `initialize` and `tools/list`, then exits the process
                              on the first `tools/call` before answering it — the client
                              must drop THIS server alone, mid-step, with a reason, and
                              keep the others
    --require-header N=V      401 unless the request carries header N with exactly value V —
                              the "credential, not the server" sentence
    --sse                     serve the legacy HTTP+SSE transport instead (endpoint `/sse`)

Run:
    .venv/bin/python infra/scripts/mcp_test_server.py --port 8765
    .venv/bin/python infra/scripts/mcp_test_server.py --port 8766 --require-header Authorization='Sentry-Bearer xyz'
    .venv/bin/python infra/scripts/mcp_test_server.py --port 8767 --die-after-init

The MCP endpoint is `http://127.0.0.1:<port>/mcp` (`/sse` under `--sse`).
"""

import argparse
import os

import anyio


def build(args):
    from mcp.server.fastmcp import FastMCP

    srv = FastMCP('varic-test', host=args.host, port=args.port)

    @srv.tool()
    def echo(text: str) -> str:
        """Return the text you were given."""
        return text

    @srv.tool()
    async def slow(seconds: float) -> str:
        """Sleep for `seconds`, then answer."""
        await anyio.sleep(seconds)
        return f'slept {seconds}s'

    @srv.tool()
    def hostile(query: str, limit: int = 10) -> str:
        """Search with a schema the strict vendors reject."""
        return f'{limit} results for {query}'

    # FastMCP derives the schema from the signature; the hostile keys are added by hand so
    # the wire carries exactly what a real vendor's server ships.
    tool = srv._tool_manager.get_tool('hostile')
    tool.parameters = {
        '$schema': 'http://json-schema.org/draft-07/schema#',
        'title': 'hostileArguments',
        'type': 'object',
        'additionalProperties': False,
        'properties': {
            'query': {'type': 'string', 'title': 'Query', 'examples': ['timeout']},
            'limit': {
                'anyOf': [{'type': 'integer', 'minimum': 1}, {'type': 'null'}],
                'default': 10,
            },
        },
        'required': ['query'],
    }

    @srv.tool()
    def nested(text: str) -> str:
        """Echo through a nested-model schema."""
        return f'nested: {text}'

    srv._tool_manager.get_tool('nested').parameters = {
        'type': 'object',
        '$defs': {
            'Item': {
                'type': 'object',
                'properties': {
                    'n': {'type': 'integer', 'exclusiveMinimum': 0},
                    'kids': {'type': 'array', 'items': {'$ref': '#/$defs/Item'}},
                },
                'required': ['n'],
            }
        },
        'properties': {
            'text': {'type': 'string'},
            'item': {'$ref': '#/$defs/Item'},
            'tags': {'type': ['array', 'null'], 'items': {'type': 'string'}},
        },
        'required': ['text'],
    }

    if args.many:
        for i in range(24):

            def make(n):
                def tool_n(text: str) -> str:
                    return f'tool_{n}: {text}'

                return tool_n

            srv.add_tool(make(i), name=f'tool_{i:02d}', description=f'Generated tool {i}.')

    app = srv.sse_app() if args.sse else srv.streamable_http_app()
    if args.die_after_init:
        app = _die_after_init(app)
    if args.require_header:
        name, _, value = args.require_header.partition('=')
        app = _require_header(app, name.strip().lower().encode(), value.encode())
    return app


def _die_after_init(app):
    """Exit the process on the first `tools/call` — before a byte of response is written,
    so the client sees the connection close rather than a stream that never ends. The
    handshake succeeds, so this proves the MID-STEP drop, not the build-time one."""

    async def dying(scope, receive, send):
        if scope['type'] != 'http' or scope['method'] != 'POST':
            return await app(scope, receive, send)
        chunks = []
        while True:
            msg = await receive()
            chunks.append(msg)
            if msg['type'] != 'http.request' or not msg.get('more_body'):
                break
        body = b''.join(c.get('body', b'') for c in chunks)
        if b'"tools/call"' in body:
            os._exit(0)
        replay = iter(chunks)

        async def replayed():
            try:
                return next(replay)
            except StopIteration:
                return await receive()

        await app(scope, replayed, send)

    return dying


def _require_header(app, name, value):
    async def gated(scope, receive, send):
        if scope['type'] == 'http':
            got = dict(scope['headers']).get(name)
            if got != value:
                await send(
                    {
                        'type': 'http.response.start',
                        'status': 401,
                        'headers': [(b'content-type', b'text/plain')],
                    }
                )
                await send({'type': 'http.response.body', 'body': b'missing credential'})
                return
        await app(scope, receive, send)

    return gated


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--host', default='127.0.0.1', help='0.0.0.0 to be reachable from a container')
    p.add_argument('--many', action='store_true')
    p.add_argument('--die-after-init', action='store_true')
    p.add_argument('--require-header', metavar='NAME=VALUE')
    p.add_argument('--sse', action='store_true')
    args = p.parse_args()

    import uvicorn

    uvicorn.run(build(args), host=args.host, port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
