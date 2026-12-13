"""`build()` — dial everything at once, drop each failure alone, leak nothing.

Run from services/:
    python -m unittest llm_core.sources.tests.test_build -v

Hermetic: the `dial` hook hands `build` real `SyncSession`s over ASYNC fakes (or a real
`McpSession` over a MockTransport that never answers), so the bridge, the concurrent
handshake and the finalizer are the real ones and only the server is faked.
"""

import asyncio
import gc
import threading
import time
import unittest

import httpx

from .. import build
from ..loop_thread import SyncSession
from ..mcp_sdk import McpSession, SourceDown, SourceLimited


class _Emit:
    def __init__(self):
        self.events = []

    def __call__(self, event):
        self.events.append(event)

    def of(self, kind):
        return [e for e in self.events if e['kind'] == kind]


class _Async:
    """An `McpSession`-shaped fake: async open / list_tools / call_tool / close."""

    def __init__(self, name, tools=('one',), fail=None, delay=0.0):
        self.name = name
        self._tools = [{'name': t, 'description': '', 'input_schema': {}} for t in tools]
        self.fail = fail
        self.delay = delay
        self.closed = False

    async def open(self):
        await asyncio.sleep(self.delay)
        if self.fail is not None:
            raise self.fail

    async def list_tools(self):
        return list(self._tools)

    async def call_tool(self, name, args, timeout):
        return f'{self.name}:{name}', False

    async def close(self):
        self.closed = True


def _sources(*names):
    return [{'name': n, 'url': f'http://{n}/mcp', 'transport': 'http', 'auth': {}} for n in names]


def _dial_with(fakes):
    return lambda source, loop: SyncSession(fakes[source['name']], loop)


class DropAlone(unittest.TestCase):
    def test_a_handshake_failure_carries_the_sessions_own_sentence(self):
        """The reason is what the SESSION said, never the bridge's backstop; the `sources`
        event shows the handshake result merged with the resolver's list."""
        emit = _Emit()
        fakes = {
            'a': _Async('a'),
            'b': _Async('b', fail=SourceDown('rejected the stored credential (401)')),
            'c': _Async('c', ('three',)),
        }
        rt = build(
            _sources('a', 'b', 'c'),
            (60, 600, 30),
            emit,
            not_reached=[{'name': 'z', 'reason': 'turned off in Integrations'}],
            dial=_dial_with(fakes),
        )
        try:
            self.assertEqual([t['name'] for t in rt.tools()], ['a__one', 'c__three'])
            self.assertEqual(
                rt.unreached(), [{'name': 'b', 'reason': 'rejected the stored credential (401)'}]
            )
            event = emit.of('sources')[0]
            self.assertEqual(event['used'], ['a', 'c'])
            self.assertEqual([u['name'] for u in event['not_reached']], ['z', 'b'])
        finally:
            rt.close()
        self.assertTrue(all(f.closed for f in fakes.values()))

    def test_a_429_at_the_handshake_stays_limited_when_the_caller_reads_limits(self):
        limited = SourceLimited('answered HTTP 429', 30)
        with build(_sources('b'), (60, 600, 30), _Emit(), limits=True,
                   dial=_dial_with({'b': _Async('b', fail=limited)})) as rt:  # fmt: skip
            self.assertEqual(rt.unreached(), [{'name': 'b', 'reason': 'answered HTTP 429',
                                               'limited': True, 'retry_after': 30}])  # fmt: skip
        with build(_sources('b'), (60, 600, 30), _Emit(),
                   dial=_dial_with({'b': _Async('b', fail=limited)})) as rt:  # fmt: skip
            self.assertEqual(rt.unreached(), [{'name': 'b', 'reason': 'answered HTTP 429'}])

    def test_a_handshake_nobody_finishes_reads_the_sessions_sentence(self):
        async def never(request):
            await asyncio.sleep(30)

        def factory(headers=None, timeout=None, auth=None):
            return httpx.AsyncClient(transport=httpx.MockTransport(never))

        def dial(source, loop):
            session = McpSession(
                source['name'],
                source['url'],
                httpx_client_factory=factory,
                timeouts={'handshake': 0.2},
            )
            return SyncSession(session, loop, handshake=0.2)

        with build(_sources('slow'), (60, 600, 30), _Emit(), dial=dial) as rt:
            self.assertEqual(
                rt.unreached(), [{'name': 'slow', 'reason': 'did not answer within 0.2 s'}]
            )


class Concurrency(unittest.TestCase):
    def test_dials_run_at_once_and_the_budget_clock_starts_before_them(self):
        fakes = {'a': _Async('a', delay=0.4), 'b': _Async('b', delay=0.4)}
        started = time.monotonic()
        with build(_sources('a', 'b'), (60, 600, 30), _Emit(), dial=_dial_with(fakes)) as rt:
            took = time.monotonic() - started
            self.assertLess(took, 0.7, f'serial dials would take 0.8 s; took {took:.2f}')
            self.assertGreaterEqual(rt.report()['seconds'], 0.4)
            self.assertEqual(len(rt.tools()), 2)


class NothingLeaks(unittest.TestCase):
    def test_no_sources_spawns_no_thread(self):
        before = threading.active_count()
        rt = build([], (60, 600, 30), _Emit())
        self.assertEqual(threading.active_count(), before)
        self.assertEqual(rt.tools(), [])
        rt.close()

    def test_fifty_builds_without_close_leave_the_thread_count_unchanged(self):
        before = threading.active_count()
        for i in range(50):
            fakes = {'a': _Async('a')}
            build(_sources('a'), (60, 600, 30), _Emit(), dial=_dial_with(fakes))
        gc.collect()
        deadline = time.monotonic() + 5
        while threading.active_count() != before and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(threading.active_count(), before)

    def test_it_is_a_context_manager_that_closes(self):
        fakes = {'a': _Async('a')}
        with build(_sources('a'), (60, 600, 30), _Emit(), dial=_dial_with(fakes)) as rt:
            self.assertEqual(rt.call('a__one', {}), ('a:one', False))
        self.assertTrue(fakes['a'].closed)
        self.assertEqual(rt.tools(), [])


if __name__ == '__main__':
    unittest.main()
