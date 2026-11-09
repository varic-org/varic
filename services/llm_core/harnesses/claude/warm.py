"""The warm SDK session registry — one live CLI subprocess reused across calls.

Split out of agent_sdk.py (500-line file-size ratchet). Holds the registry state
(`_WARM_SESSIONS`, `_WARM_STATS`, `_WARM_LOCK`, `_WARM_GENERATION`), the injectable
client factory, `_WarmSDKSession` itself, and acquire/evict. `WarmCallCancelled`
lives here rather than with the hedge because it is what a warm CALL raises; the
hedge is one of the things that causes it, and importing it the other way would
make warm↔hedge a cycle.

Registry containers are mutated, never rebound, so sdk_hedge.py and agent_sdk.py
may hold them by value — the suite reaches into the same dict objects
(`agent_sdk._WARM_SESSIONS.clear()`). Everything the suite REBINDS
(`COMPLETION_STALL_S`, `COMPLETION_TOTAL_S`, `_DISCONNECT_TIMEOUT_S`,
`_kill_cli_subprocess`) is reached through `sdk` instead.
"""

import logging
import threading
import time
import uuid
from concurrent.futures import CancelledError

from ...catalog.model_catalog_gen import vendor_model
from .auth import _sdk_env
from .ns import sdk
from .result import TurnResult
from .stream import _drive_completion

_log = logging.getLogger('orchestrator.agent_sdk')


# ── warm SDK session (Preview v2 P0.1 — flag-gated, default OFF) ─────────────
# VARIC_WARM_SDK=1 keeps ONE connected ClaudeSDKClient (= one CLI subprocess)
# resident per (model, sha256(system), oauth_token) and replays tool-free
# completions through it — killing the per-call connect/spawn/teardown tax that
# dominates Beat-1 latency. Flag off = the cold path, untouched. Only
# run_completion is warmed; run_turn (agentic chat) stays cold. Every call still
# gets a FRESH session_id, so completions never share conversation state.
# T-201 layers TTFT hedging on top of this registry (see the hedging block below):
# it is warm-path-only, so it inherits VARIC_WARM_SDK's default-off blast radius.

_warm_client_factory = None
_WARM_LOCK = threading.Lock()
_WARM_SESSIONS = {}
_WARM_GENERATION = 0
_WARM_STATS = {
    'hits': 0,
    'misses': 0,
    'evictions': 0,
    'cold_fallbacks': 0,
    'recycles': 0,
    'hedges': 0,
    'hedge_wins': 0,
}


def set_warm_client_factory(factory) -> None:
    """factory(system=..., model=..., oauth_token=...) -> an async client with the
    ClaudeSDKClient surface (connect/query/receive_response/disconnect). None
    restores the real SDK client. Test seam, mirroring set_runner_factory."""
    global _warm_client_factory
    _warm_client_factory = factory


def warm_stats() -> dict:
    """Counters for the warm registry. hits = reused a resident session; misses =
    had to build one (recycles are the max-calls subset of misses); evictions =
    idle-TTL/dead-subprocess/poisoned/hedge-loser discards; cold_fallbacks = calls
    served by the cold path after a warm build or query failure; hedges = calls on
    which a TTFT hedge actually fired (T-201) and hedge_wins = the subset the HEDGE
    answered (hedges - hedge_wins = the primary won and the hedge was reaped).
    `sessions` is the live registry size — with hedging that is bounded by 2 per
    key (primary + hedge lane), never a growing set."""
    with _WARM_LOCK:
        return {'sessions': len(_WARM_SESSIONS), **_WARM_STATS}


class WarmCallCancelled(RuntimeError):
    """A warm call was interrupted because its side LOST a hedge race (or its
    session was cancelled out from under it). Deliberately an Exception, never a
    bare CancelledError: a BaseException here would sail past every `except
    Exception` handler on the warm path. The race swallows it for the loser; a
    stray caller that lands on a cancelled session sees it as an ordinary warm
    failure and is served cold."""


def _build_warm_client(system, model, oauth_token):
    if _warm_client_factory is not None:
        return _warm_client_factory(system=system, model=model, oauth_token=oauth_token)
    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

    # Mirrors the cold _run_completion_async options exactly — in particular
    # include_partial_messages stays LOAD-BEARING for the stall detector.
    options = ClaudeAgentOptions(
        system_prompt=system,
        model=vendor_model(model),
        allowed_tools=[],
        setting_sources=[],
        permission_mode='default',
        max_turns=1,
        env=_sdk_env(oauth_token),
        extra_args={'tools': ''},
        include_partial_messages=True,
    )
    return ClaudeSDKClient(options=options)


def _transport_alive(client) -> bool:
    """Shape-tolerant liveness probe on the CLI subprocess under a resident client
    (same private-attr reach as _kill_cli_subprocess). An unknown shape (e.g. a
    test fake without a transport) counts as alive — only a provably-exited
    subprocess evicts."""
    try:
        proc = getattr(getattr(client, '_transport', None), '_process', None)
        if proc is None:
            return True
        return getattr(proc, 'returncode', None) is None
    except Exception:  # noqa: BLE001 — a health probe must never take the caller down
        return True


class _WarmSDKSession:
    """One resident, connected client on a PRIVATE long-lived event-loop thread.
    The SDK client has loop affinity, and _run_coro_blocking's throwaway per-call
    loop cannot host a resident object — so each session owns its loop and calls
    hop onto it via run_coroutine_threadsafe. `lock` serializes the strictly
    single-flight client; a FRESH session_id per call keeps completions isolated
    even though the subprocess is shared."""

    def __init__(self, key, generation, client):
        import asyncio

        self.key = key
        self.generation = generation
        self.client = client
        self.call_count = 0
        # The CLI's OWN conversation id, learned from the first turn's ResultMessage.
        # The per-query session_id we pass is NOT echoed back (verified against
        # claude_agent_sdk 0.2.108), so this learned id — stable for the life of the
        # client — is the only sound desync signal.
        self.cli_session_id = None
        self.last_used = time.monotonic()
        self.lock = threading.Lock()
        self._closed = False
        self._retired = False
        # Hedge support (T-201): the in-flight call's future, so a LOSING side can
        # be interrupted from another thread, and a sticky flag so a cancel that
        # arrives before the submit still lands.
        self._inflight = None
        self._cancelled = False
        self._loop = asyncio.new_event_loop()

        def _spin():
            asyncio.set_event_loop(self._loop)
            try:
                self._loop.run_forever()
            finally:
                # Release the selector/self-pipe fds NOW — an evicted session must
                # not leak them until GC (G4 soak churns sessions for hours).
                self._loop.close()

        self._thread = threading.Thread(target=_spin, daemon=True, name=f'warm-sdk-gen{generation}')
        self._thread.start()

    def _submit(self, coro, timeout, track=False):
        import asyncio

        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        if track:
            # Published BEFORE the wait so cancel_inflight() can reach it. Only the
            # completion submit is tracked — connect/disconnect are never hedged.
            self._inflight = fut
            # Dekker's rule on (_cancelled, _inflight): cancel_inflight() writes
            # _cancelled THEN reads _inflight, so re-reading _cancelled AFTER
            # publishing guarantees at least one side sees the other. Without this
            # re-read, a reap that lands between run()'s entry check and this
            # publish drops its cancel entirely — the LOSING generation then
            # streams on (real subscription cost) and holds its CLI subprocess for
            # the whole ceiling, because retire() defers teardown to the unwind
            # that now never comes.
            if self._cancelled:
                fut.cancel()
        try:
            return fut.result(timeout)
        except BaseException:
            fut.cancel()
            raise
        finally:
            if track:
                self._inflight = None

    def cancel_inflight(self) -> None:
        """Interrupt this session's in-flight completion from ANOTHER thread (the
        hedge reaper). Cancelling the concurrent future cancels the task on the
        session loop, so `_drive_completion` unwinds out of its receive instead of
        waiting out a stalled stream. The sticky `_cancelled` flag closes the race
        where the cancel lands before the submit. AFTERWARDS THE SESSION IS
        POISONED (half-consumed stream on a shared subprocess) and MUST be evicted,
        never reused — `_reap_race_loser` does exactly that. Never raises."""
        self._cancelled = True
        fut = self._inflight
        if fut is not None:
            try:
                fut.cancel()
            except Exception:  # noqa: BLE001 — best-effort interrupt
                pass

    def connect(self):
        # Bounded like the cold path's connect-under-stall — a wedge during spawn
        # must fail the build (→ cold fallback), never hang the caller.
        self._submit(self.client.connect(), sdk.COMPLETION_STALL_S)

    def run(self, prompt, attachments, model, on_progress) -> TurnResult:
        with self.lock:
            if self._closed:
                raise RuntimeError('warm session closed')
            if self._cancelled:
                raise WarmCallCancelled('warm session was cancelled (hedge loser)')
            try:
                self.call_count += 1
                session_id = uuid.uuid4().hex  # never 'default' — no cross-call carryover

                async def _send():
                    await self.client.query(
                        sdk._query_arg(prompt, attachments), session_id=session_id
                    )

                try:
                    (text, tok_in, tok_out, started, events, out_chars, seen_sid) = self._submit(
                        _drive_completion(
                            self.client,
                            _send,
                            model,
                            on_progress,
                            expected_session_id=self.cli_session_id,
                        ),
                        sdk.COMPLETION_TOTAL_S + 300,
                        track=True,
                    )
                    if seen_sid and not self.cli_session_id:
                        # First turn on this client: LEARN the CLI's conversation id.
                        # Later turns compare against it (the desync signal).
                        self.cli_session_id = seen_sid
                except CancelledError:
                    # Normalized to an Exception: a bare CancelledError is a
                    # BaseException and would sail past the warm path's handlers.
                    raise WarmCallCancelled('warm call interrupted (hedge loser)') from None
                self.last_used = time.monotonic()
                _log.info(
                    'completion done (model=%s): %.0fs, %d events, %d output chars',
                    model,
                    time.monotonic() - started,
                    events,
                    out_chars,
                )
                return TurnResult(text, tok_in, tok_out)
            finally:
                # A retire() that arrived mid-call deferred its teardown to us —
                # run it while we still hold the lock, whether we returned or raised.
                if self._retired:
                    self.close()

    def retire(self) -> None:
        """Teardown that never lands under an in-flight call. close() stops the
        session loop — doing that while a completion is pending on it FREEZES the
        caller's future (it would block the full backstop, then surface as a bogus
        TimeoutError that skips cold fallback). So: close now only if the session
        is idle (lock free); otherwise flag it and the in-flight run's finally
        performs the close the moment it finishes. Idempotent; never raises."""
        if self.lock.acquire(blocking=False):
            try:
                self.close()
            finally:
                self.lock.release()
            return
        self._retired = True
        # The in-flight run may have finished between the failed acquire and the
        # flag set (its finally saw _retired=False) — retry once so a session that
        # just went idle can't dodge teardown forever. close() is idempotent.
        if self.lock.acquire(blocking=False):
            try:
                self.close()
            finally:
                self.lock.release()

    def close(self) -> None:
        """Bounded disconnect on the session loop, force-kill on any teardown
        failure, then stop the loop. Idempotent; never raises."""
        import asyncio

        if self._closed:
            return
        self._closed = True

        async def _bye():
            await asyncio.wait_for(self.client.disconnect(), timeout=sdk._DISCONNECT_TIMEOUT_S)

        try:
            self._submit(_bye(), sdk._DISCONNECT_TIMEOUT_S + 5)
        except Exception as exc:  # noqa: BLE001 — teardown can only be best-effort
            _log.warning(
                'warm teardown gen=%d: disconnect() failed or timed out (%s)'
                ' — force-killing the CLI subprocess',
                self.generation,
                type(exc).__name__,
            )
            sdk._kill_cli_subprocess(self.client)
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:  # noqa: BLE001 — loop already dead is fine
            pass


def _warm_acquire(key, system, model, oauth_token) -> _WarmSDKSession:
    """A healthy resident session for `key` — reuse, or evict/recycle-and-rebuild
    on idle TTL, dead subprocess, or the max-calls transcript bound. Raises on
    build/connect failure (the caller falls back cold)."""
    global _WARM_GENERATION
    ttl = sdk._env_seconds('VARIC_WARM_SDK_TTL_S', 1800, 60)
    # 20, not 200: a resident client is ONE growing conversation. The per-query
    # session_id we pass is not honoured by the CLI (verified against sdk 0.2.108 —
    # a fresh uuid still recalls the previous turn), so every call inherits the
    # prior calls' context. That is a correctness hazard on the preview-edit path
    # (a previous screen's markup in context is exactly how a wrong-screen edit
    # happens) and an unbounded prompt-cache cost, so the transcript bound is the
    # ONLY isolation we have. Recycling costs one ~1.3s spawn; carrying 200 turns
    # of other screens' markup costs correctness. Raise only with a measured reason.
    max_calls = sdk._env_int('VARIC_WARM_SDK_MAX_CALLS', 20, 1)
    stale = None
    reason = None
    with _WARM_LOCK:
        session = _WARM_SESSIONS.get(key)
        if session is not None:
            if time.monotonic() - session.last_used > ttl:
                reason = 'idle-ttl'
            elif session.call_count >= max_calls:
                reason = 'max-calls'
            elif not _transport_alive(session.client):
                reason = 'dead-subprocess'
            if reason is None:
                _WARM_STATS['hits'] += 1
                return session
            stale = _WARM_SESSIONS.pop(key)
            _WARM_STATS['recycles' if reason == 'max-calls' else 'evictions'] += 1
        _WARM_STATS['misses'] += 1
        _WARM_GENERATION += 1
        generation = _WARM_GENERATION
    if stale is not None:
        _log.info(
            'warm session gen=%d %s (reason=%s)',
            stale.generation,
            'recycled' if reason == 'max-calls' else 'evicted',
            reason,
        )
        stale.retire()  # NOT close(): another thread's call may be in flight on it
    client = _build_warm_client(system, model, oauth_token)
    session = _WarmSDKSession(key, generation, client)
    try:
        session.connect()
    except BaseException:
        session.close()
        raise
    _log.info('warm session gen=%d created (model=%s)', generation, model)
    with _WARM_LOCK:
        winner = _WARM_SESSIONS.setdefault(key, session)
    if winner is not session:  # lost a build race — keep the registered one
        session.close()
    return winner


def _warm_evict(key, session, reason) -> None:
    with _WARM_LOCK:
        if _WARM_SESSIONS.get(key) is session:
            del _WARM_SESSIONS[key]
        _WARM_STATS['evictions'] += 1
    _log.info('warm session gen=%d evicted (reason=%s)', session.generation, reason)
    session.retire()  # NOT close(): another thread's call may be in flight on it
