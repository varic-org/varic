"""The async→sync bridge (D1a) — the seam where a hang becomes a wedged celery worker.

Run from services/:
    python -m unittest llm_core.sources.tests.test_loop_thread -v

Hermetic: no SDK, no socket. The four properties §10b names as the mitigation for the
epic's top risk: a timeout RETURNS and the thread survives it; `close()` is bounded even
when the loop is wedged; a closed bridge refuses rather than deadlocks; and no loop or
thread is leaked per step.
"""

import asyncio
import threading
import time
import unittest

from ..loop_thread import CLOSED, LoopThread, SyncSession


async def _value(v):
    return v


async def _sleep(seconds):
    await asyncio.sleep(seconds)
    return 'woke'


class TheBridge(unittest.TestCase):
    def test_a_coroutine_runs_on_the_loop_thread_and_the_answer_comes_back(self):
        bridge = LoopThread()
        try:
            self.assertEqual(bridge.run(_value(42), timeout=1), 42)
        finally:
            bridge.close()

    def test_a_timeout_returns_and_the_thread_survives(self):
        """The whole reason the facade exists: a slow server must cost the caller the
        timeout and nothing else — the next call works on the same thread."""
        bridge = LoopThread()
        try:
            with self.assertRaises(TimeoutError) as caught:
                bridge.run(_sleep(5), timeout=0.05)
            self.assertIn('0.05', str(caught.exception))
            self.assertEqual(bridge.run(_value('still here'), timeout=1), 'still here')
        finally:
            bridge.close()

    def test_close_is_bounded_on_a_wedged_loop(self):
        """A coroutine that blocks the loop thread synchronously — the worst case, a
        library that never yields. `close()` must come back inside its bound."""
        bridge = LoopThread()

        async def wedge():
            time.sleep(1.5)

        with self.assertRaises(TimeoutError):
            bridge.run(wedge(), timeout=0.05)
        started = time.monotonic()
        bridge.close(bound=0.2)
        self.assertLess(time.monotonic() - started, 1.0)

    def test_a_closed_bridge_refuses_by_name_rather_than_hanging(self):
        bridge = LoopThread()
        bridge.close()
        with self.assertRaises(RuntimeError) as caught:
            bridge.run(_value(1), timeout=1)
        self.assertIn('closed', str(caught.exception))

    def test_a_task_deaf_to_cancellation_still_lets_the_loop_close_within_the_bound(self):
        bridge = LoopThread()

        async def deaf():
            while True:
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    continue

        bridge._loop.call_soon_threadsafe(lambda: bridge._loop.create_task(deaf()))
        started = time.monotonic()
        bridge.close(bound=0.5)
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertTrue(bridge._loop.is_closed())

    def test_close_is_idempotent(self):
        bridge = LoopThread()
        bridge.close()
        bridge.close()

    def test_no_thread_is_leaked_per_step(self):
        before = threading.active_count()
        for _ in range(3):
            bridge = LoopThread()
            bridge.run(_value(1), timeout=1)
            bridge.close()
        self.assertEqual(threading.active_count(), before)

    def test_the_thread_is_a_daemon(self):
        """A wedged server can never hold a worker process open at exit."""
        bridge = LoopThread()
        try:
            self.assertTrue(bridge.thread.daemon)
        finally:
            bridge.close()


class _FakeAsyncSession:
    def __init__(self):
        self.name = 'fake'
        self.opened = False
        self.closed = False

    async def open(self):
        self.opened = True

    async def list_tools(self):
        return [{'name': 'echo', 'description': '', 'input_schema': {'type': 'object'}}]

    async def call_tool(self, name, args, timeout):
        if name == 'slow':
            await asyncio.sleep(timeout + 5)
        return f'{name}:{args.get("text", "")}', False

    async def close(self):
        self.closed = True


class TheSyncFacade(unittest.TestCase):
    def test_it_drives_the_async_session_from_a_plain_thread(self):
        bridge = LoopThread()
        inner = _FakeAsyncSession()
        session = SyncSession(inner, bridge)
        try:
            session.open()
            self.assertTrue(inner.opened)
            self.assertEqual(session.tools()[0]['name'], 'echo')
            self.assertEqual(session.call('echo', {'text': 'hi'}, timeout=1), ('echo:hi', False))
        finally:
            session.close()
            bridge.close()
        self.assertTrue(inner.closed)

    def test_the_facade_has_a_backstop_timeout_of_its_own(self):
        """The session enforces the per-call timeout itself; the bridge's own wait is one
        second longer, so a session that forgot cannot hang the caller either."""
        bridge = LoopThread()
        session = SyncSession(_FakeAsyncSession(), bridge)
        try:
            with self.assertRaises(TimeoutError):
                session.call('slow', {}, timeout=0.05)
        finally:
            bridge.close()


class CloseRacesAnInFlightCall(unittest.TestCase):
    def test_a_close_under_a_slow_call_returns_within_a_slice_with_the_closed_sentence(self):
        """The worker used to sit in `future.result(timeout)` for the whole per-call
        timeout and then blame the server. Closing the step must free it promptly."""
        import contextlib
        import io

        bridge = LoopThread()
        out = {}
        stderr = io.StringIO()

        def worker():
            started = time.monotonic()
            try:
                bridge.run(_sleep(6), timeout=30)
            except RuntimeError as exc:
                out['error'] = str(exc)
            out['took'] = time.monotonic() - started

        with contextlib.redirect_stderr(stderr):
            t = threading.Thread(target=worker)
            t.start()
            time.sleep(0.5)
            bridge.close()
            t.join(5)
            time.sleep(0.2)  # let any late callback on a closed loop surface
        self.assertFalse(t.is_alive())
        self.assertEqual(out.get('error'), CLOSED)
        self.assertLess(out['took'], 2.0, out)
        self.assertNotIn('Event loop is closed', stderr.getvalue())


class CloseShutsTheLoopDownCleanly(unittest.TestCase):
    """An SSE reader a transport leaves suspended, and a task that needs a few turns of the loop
    to unwind, are finished before the loop stops: otherwise they are finalised on a stopped or
    closed loop ("Task was destroyed but it is pending", "aclose was never awaited")."""

    def test_an_open_async_generator_is_closed(self):
        bridge, closed, kept = LoopThread(), [], []

        async def lines():
            try:
                while True:
                    yield 'data'
            finally:
                closed.append('reader')

        async def read_one():
            reader = lines()
            kept.append(reader)  # held, as a transport's stream holds its reader
            return await reader.__anext__()

        self.assertEqual(bridge.run(read_one(), 2), 'data')
        bridge.close()
        self.assertEqual(closed, ['reader'])

    def test_a_task_unwinds_all_the_way_before_the_loop_stops(self):
        bridge, cleaned = LoopThread(), []

        async def holder():
            try:
                await asyncio.sleep(60)
            finally:
                for _ in range(3):
                    await asyncio.sleep(0)
                cleaned.append('holder')

        async def start():
            asyncio.ensure_future(holder())

        bridge.run(start(), 2)
        bridge.close()
        self.assertEqual(cleaned, ['holder'])


if __name__ == '__main__':
    unittest.main()
