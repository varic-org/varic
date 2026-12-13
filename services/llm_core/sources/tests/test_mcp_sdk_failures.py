"""The owned client when the server misbehaves — the failure shapes bughunter reproduced.

Run from services/:
    python -m unittest llm_core.sources.tests.test_mcp_sdk_failures -v

Hermetic, same fake server as `test_mcp_sdk.py` (imported from there). Nothing here
touches a real server; the kill-mid-call case is ALSO proved on the wire by the PR's
real-wire run against `infra/scripts/mcp_test_server.py`.
"""

import asyncio
import logging
import sys
import unittest

import httpx

from ..mcp_sdk import McpSession, SourceDown, SourceLimited, SourceTimeout
from .test_mcp_sdk import _FakeServer, _open, _run

_FAST_PROBE = {'probe_interval': 0.05, 'probe': 0.2}


class AServerKilledDuringACall(unittest.TestCase):
    def test_is_dropped_on_that_call_well_before_the_timeout(self):
        """The SDK swallows the stream's EOF and retries silently, so a request in flight
        would burn the whole per-call timeout and read as 'timed out'. The session pings
        between wait slices; the ping fails the moment the server is gone."""

        async def go():
            server = _FakeServer(slow=60)
            session = await _open(server, timeouts=_FAST_PROBE)
            loop = asyncio.get_running_loop()
            loop.call_later(0.1, setattr, server, 'killed', True)
            started = loop.time()
            with self.assertRaises(SourceDown) as caught:
                await session.call_tool('echo', {}, 5)
            elapsed = loop.time() - started
            await session.close()
            return str(caught.exception), elapsed

        reason, elapsed = _run(go())
        self.assertIn('could not be reached', reason)
        self.assertLess(elapsed, 1.0)

    def test_a_slow_but_live_server_is_a_timeout_not_a_drop(self):
        async def go():
            server = _FakeServer(slow=1)
            session = await _open(server, timeouts=_FAST_PROBE)
            with self.assertRaises(SourceTimeout):
                await session.call_tool('echo', {}, 0.3)
            pings = [r for r in server.requests if b'"ping"' in (r.content or b'')]
            server.slow = 0
            got = await session.call_tool('echo', {'text': 'after'}, 5)
            await session.close()
            return got, len(pings)

        got, pings = _run(go())
        self.assertEqual(got, ('echo:{"text": "after"}', False))
        self.assertGreaterEqual(pings, 1)

    def test_a_server_that_stops_answering_pings_is_dropped(self):
        async def go():
            server = _FakeServer(slow=60)
            session = await _open(server, timeouts=_FAST_PROBE)
            server.wedged = True
            with self.assertRaises(SourceDown) as caught:
                await session.call_tool('echo', {}, 5)
            await session.close()
            return str(caught.exception)

        self.assertEqual(_run(go()), 'could not be reached (stopped answering)')


class ARateLimitedCall(unittest.TestCase):
    def _limited(self, headers):
        class _Limits(_FakeServer):
            async def handler(self, request):
                if request.method == 'POST' and b'tools/call' in request.content:
                    return httpx.Response(429, headers=headers, text='slow down')
                return await super().handler(request)

        async def go():
            session = await _open(_Limits(), timeouts=_FAST_PROBE)
            try:
                with self.assertRaises(SourceLimited) as caught:
                    await session.call_tool('echo', {}, 5)
            finally:
                await session.close()
            return caught.exception

        return _run(go())

    def test_a_429_is_limited_with_its_retry_after(self):
        got = self._limited({'Retry-After': '7'})
        self.assertEqual((str(got), got.retry_after), ('answered HTTP 429', 7))

    def test_a_429_without_a_number_has_no_retry_after(self):
        self.assertIsNone(self._limited({}).retry_after)


class AfterClose(unittest.TestCase):
    def test_requests_say_closed_rather_than_raising_attribute_error(self):
        async def go():
            session = await _open(_FakeServer())
            await session.close()
            reasons = []
            for coro in (session.list_tools(), session.call_tool('echo', {}, 1)):
                with self.assertRaises(SourceDown) as caught:
                    await coro
                reasons.append(str(caught.exception))
            return reasons

        self.assertEqual(_run(go()), ['closed', 'closed'])

    def test_a_session_never_opened_says_the_same(self):
        async def go():
            session = McpSession('x', 'http://fake/mcp', httpx_client_factory=_FakeServer().factory)
            with self.assertRaises(SourceDown) as caught:
                await session.list_tools()
            return str(caught.exception)

        self.assertEqual(_run(go()), 'closed')


class WhenTheSdkIsMissing(unittest.TestCase):
    def test_open_names_the_package_rather_than_a_timeout(self):
        saved = {k: sys.modules.get(k) for k in ('mcp', 'mcp.client', 'mcp.client.session')}
        try:
            for k in saved:
                sys.modules[k] = None  # `import mcp.client.session` now raises ImportError
            with self.assertRaises(SourceDown) as caught:
                _run(_open(_FakeServer()))
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        self.assertEqual(str(caught.exception), 'the mcp package is not installed')


class TheLog(unittest.TestCase):
    def test_a_query_string_credential_never_reaches_the_httpx_log(self):
        """httpx logs the full request URL at INFO on every request; a token in the query
        string would land in the celery log on every call."""

        async def go():
            session = McpSession(
                'q', 'http://fake/mcp?api_key=SECRET', httpx_client_factory=_FakeServer().factory
            )
            await session.open()
            await session.list_tools()
            await session.close()
            return logging.getLogger('httpx').filters

        with self.assertLogs('httpx', level='INFO') as cm:
            filters_after = _run(go())
        self.assertTrue(cm.output, 'httpx logged nothing — the assertion would be vacuous')
        self.assertFalse([line for line in cm.output if 'SECRET' in line], cm.output)
        self.assertTrue([line for line in cm.output if '[redacted]' in line], cm.output)
        self.assertEqual(filters_after, [])  # removed with the last open session

    def test_the_sdk_transport_loggers_are_redacted_too_while_a_session_is_open(self):
        """`mcp.client.streamable_http` and `mcp.client.sse` log the endpoint they
        connect to at DEBUG; with the root at DEBUG a query-string token would land in
        the log through them just as through httpx."""
        from .. import mcp_sdk

        names = ('mcp.client.streamable_http', 'mcp.client.sse')
        mcp_sdk._filter_installed(+1)
        try:
            for name in names:
                with self.assertLogs(name, level='DEBUG') as cm:
                    logging.getLogger(name).debug(
                        'Connecting to %s', 'http://fake/mcp?api_key=SECRET'
                    )
                    logging.getLogger(name).debug('GET http://fake/sse?token=SECRET')
                self.assertFalse([line for line in cm.output if 'SECRET' in line], cm.output)
                self.assertEqual(len([line for line in cm.output if '[redacted]' in line]), 2)
        finally:
            mcp_sdk._filter_installed(-1)
        for name in names:
            self.assertEqual(logging.getLogger(name).filters, [])


class AnErrorWithNoDetail(unittest.TestCase):
    def test_reads_failed_no_detail_given(self):
        async def go():
            session = await _open(_FakeServer())
            try:
                return await session.call_tool('boom_empty', {}, 5)
            finally:
                await session.close()

        self.assertEqual(_run(go()), ('boom_empty failed (no detail given)', True))


class AProbeIsNotAnAnswer(unittest.TestCase):
    def test_a_ping_error_reply_still_counts_as_alive(self):
        """A server that answers `ping` with a JSON-RPC error is answering."""

        class _NoPing(_FakeServer):
            async def handler(self, request):
                if b'"ping"' in (request.content or b''):
                    body = __import__('json').loads(request.content)
                    return httpx.Response(
                        200,
                        headers={'content-type': 'application/json'},
                        json={
                            'jsonrpc': '2.0',
                            'id': body['id'],
                            'error': {'code': -32601, 'message': 'no ping'},
                        },
                    )
                return await super().handler(request)

        async def go():
            server = _NoPing(slow=0.3)
            session = await _open(server, timeouts=_FAST_PROBE)
            got = await session.call_tool('echo', {'text': 'x'}, 5)
            await session.close()
            return got

        self.assertEqual(_run(go()), ('echo:{"text": "x"}', False))


if __name__ == '__main__':
    unittest.main()
