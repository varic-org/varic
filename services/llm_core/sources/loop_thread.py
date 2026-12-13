"""The sync facade over the asyncio-only SDK (OWNED_MCP_CLIENT §D1a).

The `mcp` SDK is anyio/asyncio-only and its transports hold anyio task groups open for
the life of a session. Three of the four consuming loops are synchronous — celery tasks
and the orchestrator's thread pool — and none may `asyncio.run` per call, because a
session must stay open across calls. So each step gets ONE dedicated event-loop thread,
started when the runtime is built and stopped when the step closes, and the facade below
submits coroutines to it and waits with a timeout.

The invariants §10b names, because this is the seam where a hang becomes a wedged worker:
every `run()` has a timeout; a timeout cancels the coroutine and RETURNS; `close()` is
bounded and idempotent; the thread is a daemon; a closed bridge refuses by name.
"""

import asyncio
import concurrent.futures
import threading
import time

#: How long `close()` waits for the loop thread before giving up on it (it is a daemon).
CLOSE_BOUND = 5.0
#: `run()` waits in slices this long so a `close()` racing an in-flight call is seen
#: within one slice — not after the whole per-call timeout, blamed on the server.
WAIT_SLICE = 0.25

CLOSED = "this step's source runtime is closed"


class LoopThread:
    def __init__(self, name='sources-loop'):
        self._loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._loop.run_forever, name=name, daemon=True)
        self.thread.start()
        self._closed = False
        self._pending = set()
        self._lock = threading.Lock()

    def run(self, coro, timeout):
        """Run `coro` on the loop thread; its result, `TimeoutError` after `timeout`, or
        `RuntimeError(CLOSED)` promptly when the step closes under it."""
        with self._lock:
            if self._closed:
                coro.close()
                raise RuntimeError(CLOSED)
            future = asyncio.run_coroutine_threadsafe(coro, self._loop)
            self._pending.add(future)
        deadline = time.monotonic() + timeout
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    future.cancel()
                    raise TimeoutError(f'did not answer within {timeout:g} s')
                try:
                    return future.result(min(WAIT_SLICE, remaining))
                except concurrent.futures.TimeoutError:
                    if self._closed:
                        future.cancel()
                        raise RuntimeError(CLOSED) from None
                except concurrent.futures.CancelledError:
                    raise RuntimeError(CLOSED) from None
        finally:
            with self._lock:
                self._pending.discard(future)

    def close(self, bound=CLOSE_BOUND):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            pending = list(self._pending)
        # Outstanding callers first — each returns with the closed sentence within a
        # slice — then the loop's own tasks, then the loop.
        for future in pending:
            future.cancel()

        def stop():
            # Shutdown gets less than the join, so a shutdown that ends in its bound is always
            # seen by the join and the loop is closed; a task deaf to cancellation costs < bound.
            self._loop.create_task(self._shutdown(bound * 0.8)).add_done_callback(
                lambda _: self._loop.stop()
            )

        self._loop.call_soon_threadsafe(stop)
        self.thread.join(bound)
        if not self.thread.is_alive():
            self._loop.close()

    async def _shutdown(self, bound):
        """What `asyncio.run` does on its way out: cancel the loop's tasks and let them unwind,
        then close every async generator still open (an SSE reader the transport left behind
        is one). Stopped before this, those are finalised on a closed loop: "Task was destroyed
        but it is pending" and "coroutine ... aclose was never awaited" at exit."""
        tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        # `wait`, not `gather` under a timeout: a gather never finishes while a task ignores its
        # cancellation, so the timeout could not fire and the loop was never closed.
        deadline = self._loop.time() + bound
        if tasks:
            await asyncio.wait(tasks, timeout=bound)
        try:
            async with asyncio.timeout_at(deadline):
                await self._loop.shutdown_asyncgens()
        except TimeoutError:
            pass  # bounded like the rest of close(): the thread is a daemon


class SyncSession:
    """`open()` / `tools()` / `call()` / `close()` for one async session, from any thread.

    The session enforces the per-call timeout itself (it can race the request against
    its own "dead" signal); the bridge's wait is one second longer as a backstop, so a
    session that forgot cannot hang the caller either.
    """

    def __init__(self, session, loop, handshake=20.0):
        self.session = session
        self.name = session.name
        self._loop = loop
        self._handshake = handshake

    def open(self):
        self._loop.run(self.session.open(), self._handshake + 1)

    def tools(self):
        return self._loop.run(self.session.list_tools(), self._handshake + 1)

    def call(self, name, args, timeout):
        return self._loop.run(self.session.call_tool(name, args, timeout), timeout + 1)

    def close(self, bound=CLOSE_BOUND):
        try:
            self._loop.run(self.session.close(), bound)
        except (TimeoutError, RuntimeError):
            pass  # bounded: a server that will not say goodbye is not worth waiting for
