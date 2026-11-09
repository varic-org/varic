"""A live conversation: one `ClaudeSDKClient` kept connected, one `query()` per message.

`agent_sdk._AgentSDKRunner.run_turn` connects, asks once and disconnects, so a second message
starts from nothing. Setup needs the opposite: the person talks while the agent works and
after it finishes, and every message lands in the SAME conversation, with everything the agent
has already read and run still in context. While nobody is talking no turn is in flight, so
no join cap or MCP timeout is counting down against a person who stepped away.

The client has loop affinity, so the session owns a private event-loop thread (the shape
`warm._WarmSDKSession` already uses) and every call hops onto it. The gate, the tally and the
round assembly are `turnkit.Turn`'s -- the same code the one-shot runner uses -- registered
ONCE at connect and reset before each message, so each message gets its own tool cap.
"""

import asyncio
import logging
import threading
import time

from . import childenv, toolset, turnkit
from .ns import sdk
from .result import TurnResult

_log = logging.getLogger('orchestrator.agent_sdk')

#: How long `connect` waits for the CLI to start and answer its first request.
_CONNECT_S = 90
#: How long `interrupt` waits for the CLI to accept the interrupt before giving up on it.
_INTERRUPT_S = 5


class ClaudeSession:
    """`say(prompt, cap) -> TurnResult`, `interrupt()`, `close()`.

    `tools` narrows the catalog tools exactly as on `run_turn`; `sources` is a duck-typed
    `SourcesRuntime` mounted as in-process tools. `turn_ceiling_s` bounds ONE `say`; None is
    the completion backstop, because a wedged CLI must still let go of the caller.
    """

    def __init__(
        self,
        *,
        system,
        model,
        tool_call_cap,
        cap_message,
        project_root=None,
        oauth_token=None,
        tools=None,
        sources=None,
        on_status=None,
        on_delta=None,
        on_round=None,
        on_tool=None,
        effort=None,
        thinking=False,
        tool_results=False,
        turn_ceiling_s=None,
    ):
        self._turn = turnkit.Turn(
            tool_call_cap,
            cap_message,
            on_status,
            on_delta,
            tool_results,
            on_round=on_round,
            on_tool=on_tool,
        )
        self._cap = tool_call_cap
        self._model = model
        self._connect_args = dict(
            system=system,
            model=model,
            project_root=project_root,
            oauth_token=oauth_token,
            tools=tools,
            sources=sources,
            effort=effort,
            thinking=thinking,
        )
        self._ceiling = turn_ceiling_s
        self._client = None
        self._closed = False
        self._lock = threading.Lock()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._spin, daemon=True, name='claude-session')
        self._thread.start()

    def _spin(self):
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_forever()
        finally:
            self._loop.close()

    def _submit(self, coro, timeout):
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout)
        except BaseException:
            fut.cancel()
            raise

    async def _connect(self):
        from claude_agent_sdk import ClaudeSDKClient

        a = self._connect_args
        options = turnkit.options(
            self._turn,
            system=a['system'],
            model=a['model'],
            max_turns=toolset.max_turns(self._cap, a['sources']),
            project_root=a['project_root'],
            tools=a['tools'],
            sources=a['sources'],
            oauth_token=a['oauth_token'],
            effort=a['effort'],
            thinking=a['thinking'],
        )
        # An allowlisted credential gets exactly its allowlist (`childenv`).
        transport = childenv.transport(options, a['oauth_token'])
        client = ClaudeSDKClient(
            options=options, **({'transport': transport} if transport is not None else {})
        )
        await client.connect()
        self._client = client

    async def _say(self, prompt, cap):
        if self._client is None:
            await self._connect()
        self._turn.reset(cap or self._cap)
        try:
            await self._client.query(prompt)
            async for message in self._client.receive_response():
                self._turn.take(message)
        finally:
            self._turn.log_done(self._model)
        return self._turn.result()

    def set_model(self, model: str) -> None:
        """The model for every later turn of this session; its history is kept."""
        with self._lock:
            self._connect_args['model'] = model
            if self._client is not None:
                self._submit(self._client.set_model(model), 30)
            self._model = model

    def connect(self) -> None:
        """Start the CLI now instead of on the first `say`. For a caller that may walk away
        from the turn: once this returns there is a process for `end_cli` to end."""
        with self._lock:
            if self._closed:
                raise RuntimeError('the session is closed')
            if self._client is None:
                self._submit(self._connect(), _CONNECT_S)

    def end_cli(self) -> None:
        """Kill the CLI under the turn in flight, from any thread, and leave the loop
        running: the turn then ends on the closed pipe and `say` raises at once. (`kill`
        stops the loop too, which strands a `say` in flight until its ceiling.) Follow
        with `close`. Never raises."""
        client = self._client
        if client is not None:
            sdk._kill_cli_subprocess(client)

    def say(self, prompt: str, cap: int | None = None) -> TurnResult:
        """One message into the conversation; returns when the agent ends its turn. The first
        call connects. A turn that overruns the ceiling closes the session: its stream is
        half-read, and a half-read stream would corrupt the next message's answer."""
        with self._lock:
            if self._closed:
                raise RuntimeError('the session is closed')
            timeout = self._ceiling or sdk.COMPLETION_TOTAL_S
            try:
                return self._submit(self._say(prompt, cap), timeout)
            except TimeoutError:
                _log.warning('session turn exceeded %ss (model=%s) — closing', timeout, self._model)
                self._close_locked()
                raise TimeoutError(f'the turn did not finish within {timeout:.0f}s') from None

    def interrupt(self) -> None:
        """Ask the agent to stop the turn in flight, from any thread. The turn then ends
        normally, so `say` returns what was said so far. Never raises."""
        client = self._client
        if client is None or self._closed:
            return
        try:
            self._submit(client.interrupt(), _INTERRUPT_S)
        except Exception as exc:  # noqa: BLE001 -- an interrupt is best-effort by nature
            _log.info('session interrupt did not land (%s)', type(exc).__name__)

    def close(self) -> None:
        """Bounded disconnect, force-kill on any teardown failure, stop the loop. Idempotent.
        A turn in flight gets `_INTERRUPT_S` to end (call `interrupt` first to hurry it); one
        that will not is abandoned and its CLI killed under it, never waited out."""
        if self._closed:
            return
        if not self._lock.acquire(timeout=_INTERRUPT_S):
            self.kill()
            return
        try:
            self._close_locked()
        finally:
            self._lock.release()

    def kill(self) -> None:
        """Take the CLI down now, from any thread, without the polite disconnect: a turn that
        will not end, or a process about to exit. Never raises, never waits."""
        self._closed = True
        if self._client is not None:
            sdk._kill_cli_subprocess(self._client)
        self._loop.call_soon_threadsafe(self._loop.stop)

    def _close_locked(self) -> None:
        if self._closed:
            return
        self._closed = True
        client = self._client
        if client is not None:
            started = time.monotonic()
            try:
                self._submit(
                    asyncio.wait_for(client.disconnect(), timeout=sdk._DISCONNECT_TIMEOUT_S),
                    sdk._DISCONNECT_TIMEOUT_S + 5,
                )
            except Exception as exc:  # noqa: BLE001 -- teardown can only be best-effort
                _log.warning(
                    'session teardown: disconnect() failed after %.0fs (%s) — force-killing',
                    time.monotonic() - started,
                    type(exc).__name__,
                )
                sdk._kill_cli_subprocess(client)
        self._loop.call_soon_threadsafe(self._loop.stop)
