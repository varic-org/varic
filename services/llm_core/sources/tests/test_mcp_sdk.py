"""The owned client on the wire, hermetically: the SDK driven through `httpx.MockTransport`.

Run from services/:
    python -m unittest llm_core.sources.tests.test_mcp_sdk -v

Every test here fakes the SERVER, not the client: the real `mcp` SDK speaks to a handler
injected through `httpx_client_factory`, so the handshake, the session id, the header
map, pagination, the per-call timeout, a 401 and a server that dies after `initialize`
are all proved without a socket. NOTHING here touches a real server — that is
`infra/scripts/mcp_test_server.py`'s job, and BUILDING_SMART_FEATURES R1 says only a run
against it may be quoted as evidence of the wire. This suite is plumbing.
"""

import asyncio
import json
import unittest

import httpx

from ..mcp_sdk import McpSession, SourceDown, SourceTimeout, describe, flatten_content

_INIT = {
    'capabilities': {'tools': {}},
    'serverInfo': {'name': 'fake', 'version': '0'},
}


def _rpc(id_, result):
    return httpx.Response(
        200,
        headers={'content-type': 'application/json', 'mcp-session-id': 'sess-1'},
        json={'jsonrpc': '2.0', 'id': id_, 'result': result},
    )


class _FakeServer:
    """A streamable-HTTP MCP server as a MockTransport handler."""

    def __init__(self, tools=None, page_size=None, die_after_init=False, status=None, slow=0):
        self.tools = tools if tools is not None else [_tool('echo')]
        self.page_size = page_size
        self.die_after_init = die_after_init
        self.status = status
        self.slow = slow
        self.killed = False  # `kill -9`: every request from now on is refused
        self.wedged = False  # alive but answering nothing, pings included
        self.requests = []

    def factory(self, headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(
            headers=headers, timeout=timeout, transport=httpx.MockTransport(self.handler)
        )

    async def handler(self, request):
        self.requests.append(request)
        if self.killed:
            raise httpx.ConnectError('All connection attempts failed')
        if self.status:
            return httpx.Response(self.status, text='nope')
        if request.method == 'GET':
            return httpx.Response(405)
        if request.method == 'DELETE':
            return httpx.Response(200)
        body = json.loads(request.content)
        method = body.get('method')
        if method == 'initialize':
            version = body['params']['protocolVersion']
            return _rpc(body['id'], {'protocolVersion': version, **_INIT})
        if method == 'notifications/initialized':
            return httpx.Response(202)
        if self.die_after_init:
            raise httpx.RemoteProtocolError('Server disconnected without sending a response.')
        if method == 'ping':
            if self.wedged:
                await asyncio.sleep(60)
            return _rpc(body['id'], {})
        if method == 'tools/list':
            return _rpc(body['id'], self._page((body.get('params') or {}).get('cursor')))
        if method == 'tools/call':
            if self.slow:
                await asyncio.sleep(self.slow)
            name, args = body['params']['name'], body['params'].get('arguments') or {}
            if name == 'boom_empty':
                return _rpc(body['id'], {'content': [], 'isError': True})
            if name == 'boom':
                return _rpc(
                    body['id'],
                    {'content': [{'type': 'text', 'text': 'it broke'}], 'isError': True},
                )
            return _rpc(
                body['id'],
                {'content': [{'type': 'text', 'text': f'{name}:{json.dumps(args)}'}]},
            )
        return httpx.Response(400, text=f'unexpected {method}')

    def _page(self, cursor):
        if not self.page_size:
            return {'tools': self.tools}
        start = int(cursor or 0)
        end = start + self.page_size
        page = {'tools': self.tools[start:end]}
        if end < len(self.tools):
            page['nextCursor'] = str(end)
        return page


def _tool(name):
    return {'name': name, 'description': f'{name} tool', 'inputSchema': {'type': 'object'}}


def _run(coro):
    return asyncio.run(coro)


async def _open(server, **kw):
    kw.setdefault('httpx_client_factory', server.factory)
    session = McpSession('logs', 'http://fake/mcp', **kw)
    await session.open()
    return session


class TheHandshake(unittest.TestCase):
    def test_initialize_then_list_then_call_then_close(self):
        async def go():
            server = _FakeServer()
            session = await _open(server)
            tools = await session.list_tools()
            self.assertEqual(
                tools,
                # `annotations` joined the canonical shape when chat had to know which
                # tools a server marks destructive (test_mcp_sdk_annotations); a server
                # that annotates nothing still carries the key, empty.
                [
                    {
                        'name': 'echo',
                        'description': 'echo tool',
                        'input_schema': {'type': 'object'},
                        'annotations': {},
                    }
                ],
            )
            self.assertEqual(
                await session.call_tool('echo', {'text': 'hi'}, 5), ('echo:{"text": "hi"}', False)
            )
            await session.close()
            return [
                json.loads(r.content).get('method') for r in server.requests if r.method == 'POST'
            ]

        methods = _run(go())
        self.assertEqual(methods[:2], ['initialize', 'notifications/initialized'])
        self.assertIn('tools/list', methods)
        self.assertIn('tools/call', methods)

    def test_the_session_id_the_server_minted_travels_on_every_later_request(self):
        async def go():
            server = _FakeServer()
            session = await _open(server)
            await session.list_tools()
            await session.close()
            return server.requests

        requests = _run(go())
        later = [
            r for r in requests if json.loads(r.content or b'{}').get('method') == 'tools/list'
        ]
        self.assertEqual(later[0].headers['mcp-session-id'], 'sess-1')

    def test_a_tool_error_comes_back_as_text_flagged_as_an_error_not_an_exception(self):
        async def go():
            session = await _open(_FakeServer())
            try:
                return await session.call_tool('boom', {}, 5)
            finally:
                await session.close()

        self.assertEqual(_run(go()), ('it broke', True))

    def test_close_is_safe_before_open_and_twice(self):
        async def go():
            session = McpSession(
                'logs', 'http://fake/mcp', httpx_client_factory=_FakeServer().factory
            )
            await session.close()
            await session.open()
            await session.close()
            await session.close()

        _run(go())


class TheStoredCredentialReachesTheWire(unittest.TestCase):
    def test_the_whole_header_map_is_sent_verbatim_including_sentry_bearer(self):
        """R329 on the wire. `Authorization: Sentry-Bearer xyz` is not rewritten, not
        refused, and every other header travels beside it."""
        auth = {
            'mode': 'headers',
            'headers': {'Authorization': 'Sentry-Bearer xyz', 'X-Tenant': 'acme'},
        }

        async def go():
            server = _FakeServer()
            session = await _open(server, auth=auth)
            await session.list_tools()
            await session.close()
            return server.requests

        for request in _run(go()):
            self.assertEqual(request.headers['Authorization'], 'Sentry-Bearer xyz')
            self.assertEqual(request.headers['X-Tenant'], 'acme')

    def test_no_headers_means_no_authorization_header_at_all(self):
        async def go():
            server = _FakeServer()
            session = await _open(server)
            await session.close()
            return server.requests

        for request in _run(go()):
            self.assertNotIn('authorization', request.headers)

    def test_a_401_is_the_credential_not_the_server(self):
        """The sentence names the credential: a source dialled with a wrong token must not
        read as a broken server, or somebody goes and "fixes" the wrong system."""
        with self.assertRaises(SourceDown) as caught:
            _run(_open(_FakeServer(status=401)))
        self.assertIn('rejected the stored credential (401)', str(caught.exception))
        self.assertNotIn('reached', str(caught.exception))

    def test_a_403_reads_the_same_way(self):
        with self.assertRaises(SourceDown) as caught:
            _run(_open(_FakeServer(status=403)))
        self.assertIn('credential (403)', str(caught.exception))


class Pagination(unittest.TestCase):
    def test_list_tools_follows_nextCursor_to_the_end(self):
        tools = [_tool(f'tool_{i:02d}') for i in range(23)]

        async def go():
            server = _FakeServer(tools=tools, page_size=10)
            session = await _open(server)
            got = await session.list_tools()
            await session.close()
            lists = [
                r
                for r in server.requests
                if json.loads(r.content or b'{}').get('method') == 'tools/list'
            ]
            return got, len(lists)

        got, pages = _run(go())
        self.assertEqual([t['name'] for t in got], [t['name'] for t in tools])
        self.assertEqual(pages, 3)


class ThePerCallTimeout(unittest.TestCase):
    def test_a_slow_call_times_out_and_the_session_still_answers(self):
        async def go():
            server = _FakeServer(slow=2)
            session = await _open(server)
            with self.assertRaises(SourceTimeout) as caught:
                await session.call_tool('echo', {}, 0.1)
            self.assertIn('0.1', str(caught.exception))
            server.slow = 0
            got = await session.call_tool('echo', {'text': 'after'}, 5)
            await session.close()
            return got

        self.assertEqual(_run(go()), ('echo:{"text": "after"}', False))


class AServerThatDiesAfterInitialize(unittest.TestCase):
    def test_the_next_request_fails_fast_with_the_reason(self):
        """The SDK swallows a dead stream and would leave the request hanging until the
        timeout; the session races every request against its own death instead."""

        async def go():
            session = await _open(_FakeServer(die_after_init=True))
            started = asyncio.get_running_loop().time()
            with self.assertRaises(SourceDown) as caught:
                await session.list_tools()
            elapsed = asyncio.get_running_loop().time() - started
            await session.close()
            return str(caught.exception), elapsed

        reason, elapsed = _run(go())
        self.assertIn('could not be reached', reason)
        self.assertLess(elapsed, 5)

    def test_a_server_nobody_answers_at_is_could_not_be_reached(self):
        def factory(headers=None, timeout=None, auth=None):
            def refuse(request):
                raise httpx.ConnectError('All connection attempts failed')

            return httpx.AsyncClient(transport=httpx.MockTransport(refuse))

        with self.assertRaises(SourceDown) as caught:
            _run(_open(_FakeServer(), httpx_client_factory=factory))
        self.assertIn('could not be reached (connection refused)', str(caught.exception))

    def test_a_handshake_nobody_finishes_is_bounded(self):
        async def go():

            async def never(request):
                await asyncio.sleep(30)

            def factory(headers=None, timeout=None, auth=None):
                return httpx.AsyncClient(transport=httpx.MockTransport(never))

            session = McpSession(
                'logs', 'http://fake/mcp', httpx_client_factory=factory, timeouts={'handshake': 0.2}
            )
            with self.assertRaises(SourceDown) as caught:
                await session.open()
            await session.close()
            return str(caught.exception)

        self.assertIn('did not answer within 0.2 s', _run(go()))


class _SseStream(httpx.AsyncByteStream):
    def __init__(self, queue):
        self.queue = queue

    async def __aiter__(self):
        yield b'event: endpoint\ndata: /messages/?session_id=s1\n\n'
        while True:
            item = await self.queue.get()
            yield b'event: message\ndata: ' + json.dumps(item).encode() + b'\n\n'


class TheSseTransport(unittest.TestCase):
    def test_transport_sse_selects_the_legacy_client_and_completes_a_handshake(self):
        async def go():
            queue = asyncio.Queue()
            seen = []

            async def handler(request):
                seen.append(request)
                if request.method == 'GET':
                    return httpx.Response(
                        200, headers={'content-type': 'text/event-stream'}, stream=_SseStream(queue)
                    )
                body = json.loads(request.content)
                if body.get('method') == 'initialize':
                    version = body['params']['protocolVersion']
                    await queue.put(
                        {
                            'jsonrpc': '2.0',
                            'id': body['id'],
                            'result': {'protocolVersion': version, **_INIT},
                        }
                    )
                elif body.get('method') == 'tools/list':
                    await queue.put(
                        {'jsonrpc': '2.0', 'id': body['id'], 'result': {'tools': [_tool('search')]}}
                    )
                return httpx.Response(202)

            def factory(headers=None, timeout=None, auth=None):
                return httpx.AsyncClient(headers=headers, transport=httpx.MockTransport(handler))

            session = McpSession(
                'legacy',
                'http://fake/sse',
                transport='sse',
                auth={'mode': 'headers', 'headers': {'X-Api-Key': 'k'}},
                httpx_client_factory=factory,
            )
            await session.open()
            tools = await session.list_tools()
            await session.close()
            return tools, seen

        tools, seen = _run(go())
        self.assertEqual([t['name'] for t in tools], ['search'])
        self.assertEqual(seen[0].method, 'GET')
        self.assertTrue(str(seen[0].url).endswith('/sse'))
        self.assertTrue(all(r.headers['X-Api-Key'] == 'k' for r in seen))
        posts = [r for r in seen if r.method == 'POST']
        self.assertTrue(all('/messages/' in str(r.url) for r in posts))


class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _Result:
    def __init__(self, content, structured=None, is_error=False):
        self.content = content
        self.structuredContent = structured
        self.isError = is_error


class FlattenContent(unittest.TestCase):
    def test_text_blocks_are_joined(self):
        got = flatten_content(
            _Result([_Block(type='text', text='a'), _Block(type='text', text='b')])
        )
        self.assertEqual(got, 'a\nb')

    def test_non_text_blocks_become_one_marked_line_each(self):
        """A tool result is a STRING on every wire; an image cannot be handed to a vendor
        as a tool result, so it is named rather than dropped."""
        got = flatten_content(
            _Result(
                [
                    _Block(type='image', data='AAAA', mimeType='image/png'),
                    _Block(type='audio', data='AAAA', mimeType='audio/wav'),
                    _Block(type='resource', resource=_Block(uri='file:///x', text='inline')),
                    _Block(type='resource', resource=_Block(uri='file:///y', blob='AAAA')),
                    _Block(type='resource_link', uri='https://z', name='z'),
                ]
            )
        )
        self.assertEqual(
            got.splitlines(),
            [
                '[image image/png, 4 base64 chars]',
                '[audio audio/wav]',
                'inline',
                '[resource file:///y]',
                '[resource link https://z]',
            ],
        )

    def test_structured_content_stands_in_when_there_is_no_text(self):
        self.assertEqual(flatten_content(_Result([], {'rows': 2})), '{"rows": 2}')

    def test_nothing_at_all_is_an_empty_string(self):
        self.assertEqual(flatten_content(_Result([])), '')


class TheReasonSentences(unittest.TestCase):
    def test_an_exception_group_is_read_through_to_its_leaf(self):
        exc = ExceptionGroup('tg', [ExceptionGroup('inner', [httpx.ConnectError('x')])])
        self.assertEqual(describe(exc), 'could not be reached (connection refused)')

    def test_a_closed_connection_and_a_transport_timeout_are_named_apart(self):
        self.assertEqual(
            describe(httpx.RemoteProtocolError('x')), 'could not be reached (connection closed)'
        )
        self.assertEqual(describe(httpx.ReadTimeout('x')), 'could not be reached (timed out)')

    def test_an_unknown_failure_still_names_its_type(self):
        self.assertIn('ValueError', describe(ValueError('odd')))


if __name__ == '__main__':
    unittest.main()
