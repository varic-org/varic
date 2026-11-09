"""TTFT hedging — a second lane started when the first is slow, first answer wins.

Split out of agent_sdk.py (500-line file-size ratchet). Holds the trigger knobs,
the race bookkeeping (`_RaceSide`, `_HedgeRace`), the two lane bodies, the loser
reaper, `_warm_hedged_call` (the entry the runner calls), and the atexit shutdown.

Depends one-way on sdk_warm.py for the registry and acquire/evict.
`_start_race_side` is PATCHED by the suite as `agent_sdk._start_race_side`, so
`_warm_hedged_call` reaches it through `sdk` — a plain module-global call here
would not see that patch, and the test would go green having pinned nothing.
"""

import atexit
import logging
import os
import threading
import time

from .ns import sdk
from .warm import _WARM_LOCK, _WARM_SESSIONS, _WARM_STATS, _warm_acquire, _warm_evict

_log = logging.getLogger('orchestrator.agent_sdk')


# ── TTFT hedging (Preview v2 T-201 — DESKTOP / subscription auth ONLY) ─────── Phase-0
# finding #5: Beat-1's warm p95 (118.9s, worst single sample 253.5s) is server-side
# TIME-TO-FIRST-TOKEN variance, not session overhead — prompt slimming was RULED OUT by
# experiment (a 20k-char prompt still sat 67s at 3 chars of output). Closed decision: on
# subscription auth a call that has produced NO output by VARIC_HEDGE_TRIGGER_S (default
# 15s) fires ONE duplicate query on a SECOND session; the first side to produce a first
# token wins; the loser is interrupted and its session taken out of service. Cloud/API
# mode NEVER hedges (metered duplicate tokens) — `_hedge_enabled` is the single gate and
# auth_mode DOMINATES the flag.
#
# Why a second SESSION and not a second query on the same client: ClaudeSDKClient
# multiplexes ONE transport — `receive_response()` (claude_agent_sdk/client.py:567)
# drains the single shared message stream and stops at the FIRST ResultMessage, so
# two concurrent queries on one client interleave into one undemultiplexable stream
# (and would trip the session_id desync assert below). Strictly one in-flight query
# per client; a hedge therefore needs its own CLI subprocess.
#
# Why the loser is interrupted by TEARDOWN and not client.interrupt(): interrupt()
# round-trips a control request through the very stream we have already abandoned,
# on a session that is by definition not responding. Cancelling the in-flight task
# and disconnecting (force-killing the subprocess on any teardown failure) is the
# reap that provably stops the losing generation.
HEDGE_TRIGGER_S = 15.0
_HEDGE_OFF_VALUES = ('off', '0', 'false', 'no')
_HEDGE_LOSER_JOIN_S = 2  # tidiness only — the loser's teardown is self-contained


def _hedge_enabled(auth_mode) -> bool:
    """The ONE hedge gate. Two conditions, in this order:

    1. auth_mode == 'subscription' — desktop only. Cloud/API-key mode pays per
       token, so a duplicate request is real money: it NEVER hedges, whatever the
       flag says (the auth check dominates and is evaluated first).
    2. VARIC_HEDGE is not off ('off'/'0'/'false'/'no', case-insensitive). Default
       on, so subscription desktop gets the p95 fix without an opt-in."""
    if auth_mode != 'subscription':
        return False
    raw = (os.environ.get('VARIC_HEDGE') or 'on').strip().lower()
    return raw not in _HEDGE_OFF_VALUES


def _hedge_trigger_s() -> float:
    """Seconds of first-token SILENCE that fires the hedge (VARIC_HEDGE_TRIGGER_S,
    default 15). Sub-second values are allowed (tests); garbage falls back to the
    default and a sub-floor value clamps up, like every other knob here."""
    return sdk._env_float('VARIC_HEDGE_TRIGGER_S', HEDGE_TRIGGER_S, 0.01)


def _hedge_key(key):
    """Registry key of the HEDGE lane for `key` — a distinct slot, so the primary
    and its hedge are two independent resident sessions (the brief's "two sessions
    per project key") and every existing lifecycle rule (idle TTL, max-calls
    recycle, dead-subprocess probe, eviction) applies to both, unchanged."""
    return tuple(key) + ('hedge',)


class _RaceSide:
    """One competitor in a hedge race: its registry key, its session (None until a
    hedge finishes acquiring one), its outcome, and a done flag."""

    __slots__ = ('name', 'key', 'session', 'result', 'error', 'done', 'thread', 'cancelled')

    def __init__(self, name, key, session=None):
        self.name = name
        self.key = key
        self.session = session
        self.result = None
        self.error = None
        self.done = threading.Event()
        self.thread = None
        self.cancelled = False


class _HedgeRace:
    """First-first-token-wins arbitration between the primary warm call and its
    hedge. `claim` is single-assignment: the first side to produce OUTPUT (or, for
    an output-free completion, the first to finish) becomes the winner, and the
    other side is interrupted. Only the winner's progress reaches the caller's
    on_progress — two interleaved feeds would corrupt the heartbeat's accounting."""

    __slots__ = ('cond', 'winner', 't0')

    def __init__(self):
        self.cond = threading.Condition()
        self.winner = None
        # When the CALL started. A hedge's own _drive_completion clock starts at
        # the hedge's spawn, so forwarding its raw elapsed_s would rewind the
        # caller's heartbeat by the whole trigger ("still generating — 0s" on a
        # call that is already 15s old). The feed is the honest-liveness surface;
        # it reports the call's age, never the winning lane's age.
        self.t0 = time.monotonic()

    def claim(self, side) -> bool:
        with self.cond:
            if self.winner is None:
                self.winner = side
            won = self.winner is side
            self.cond.notify_all()
        return won

    def finish(self, side) -> None:
        side.done.set()
        with self.cond:
            self.cond.notify_all()

    def settled(self, sides) -> bool:
        return self.winner is not None or all(s.done.is_set() for s in sides)


def _race_side_body(side, race, prompt, attachments, model, on_progress) -> None:
    """Run ONE side of the race to completion on its own thread. Never raises —
    the outcome is recorded on the side and the waiter decides what it means."""

    def _progress(elapsed_s, chars):
        if race.claim(side) and on_progress is not None:
            on_progress(time.monotonic() - race.t0, chars)

    try:
        side.result = side.session.run(prompt, attachments, model, _progress)
        race.claim(side)  # a completion that emitted zero output still claims
    except BaseException as exc:  # noqa: BLE001 — carried to the waiter, not raised
        side.error = exc
    finally:
        race.finish(side)


def _hedge_side_body(
    side, race, system, model, oauth_token, prompt, attachments, on_progress
) -> None:
    """The hedge thread: acquire the hedge-lane session FIRST (on this thread, so a
    slow connect can never delay the primary's win), then race. A hedge that cannot
    be built is a non-event — the primary keeps running and the call is unaffected."""
    try:
        side.session = _warm_acquire(side.key, system, model, oauth_token)
    except BaseException as exc:  # noqa: BLE001 — a hedge may never fail the call
        side.error = exc
        _log.info('hedge session build failed (%s) — the primary runs alone', type(exc).__name__)
        race.finish(side)
        return
    if side.cancelled:
        # The primary won while we were connecting. This session never sent a
        # query, so it is CLEAN — leave it resident for the next hedge rather than
        # tearing down a perfectly warm subprocess.
        race.finish(side)
        return
    _race_side_body(side, race, prompt, attachments, model, on_progress)


def _start_race_side(side, target, args) -> None:
    side.thread = threading.Thread(
        target=target, args=args, daemon=True, name=f'warm-race-{side.name}'
    )
    side.thread.start()


def _reap_race_loser(loser, winner) -> None:
    """Interrupt the losing side and take its session out of service. A cancelled
    stream leaves the CLI subprocess mid-turn, so the session is POISONED and is
    always evicted — which is also what stops the losing generation (teardown kills
    the subprocess). A hedge still mid-connect owns no session yet; it is flagged
    and self-cleans (keeping its clean, never-queried session resident). The join
    is tidiness only, never correctness: eviction is already complete when it runs,
    and `retire()` defers teardown to the loser's own unwind. Never raises."""
    loser.cancelled = True
    session = loser.session
    if session is not None:
        try:
            session.cancel_inflight()
        except Exception:  # noqa: BLE001 — best-effort interrupt
            pass
        _warm_evict(loser.key, session, f'hedge-loser (winner={winner.name})')
    if loser.thread is not None:
        loser.thread.join(_HEDGE_LOSER_JOIN_S)


def _warm_hedged_call(key, session, prompt, system, model, oauth_token, attachments, on_progress):
    """Run the primary warm call, racing ONE hedge on a second session when the
    primary has produced no first token by the trigger.

    Returns (result, error, hedge_winner, win_key, win_session): hedge_winner is
    None when no duplicate request went out, else the side that answered
    ('primary' | 'hedge'). The caller applies its normal warm failure policy (evict
    + cold fallback / re-raise TimeoutError) to the WINNER's session — the loser
    has already been reaped here."""
    race = _HedgeRace()
    primary = _RaceSide('primary', key, session)
    sdk._start_race_side(
        primary, _race_side_body, (primary, race, prompt, attachments, model, on_progress)
    )

    trigger = _hedge_trigger_s()
    with race.cond:
        race.cond.wait_for(
            lambda: race.winner is not None or primary.done.is_set(), timeout=trigger
        )

    sides = [primary]
    hedge = None
    if race.winner is None and not primary.done.is_set():
        hedge = _RaceSide('hedge', _hedge_key(key))
        _log.info('hedge fired (model=%s): no first token in %.1fs', model, trigger)
        try:
            sdk._start_race_side(
                hedge,
                _hedge_side_body,
                (hedge, race, system, model, oauth_token, prompt, attachments, on_progress),
            )
        except BaseException as exc:  # noqa: BLE001 — a hedge is never a new failure
            # Thread exhaustion must not convert a running primary into a hard
            # error: raising here would abandon an in-flight completion whose
            # session stays registered, so the NEXT caller blocks on its lock for
            # the whole generation. Un-fired hedge = the un-hedged path exactly.
            _log.info(
                'hedge thread could not start (%s) — the primary runs alone', type(exc).__name__
            )
            hedge = None
        else:
            with _WARM_LOCK:
                _WARM_STATS['hedges'] += 1
            sides.append(hedge)

    backstop = sdk.COMPLETION_TOTAL_S + 300
    with race.cond:
        race.cond.wait_for(lambda: race.settled(sides), timeout=backstop)
    # No claim at all ⇒ every side failed; the primary's error is the honest one to
    # surface (the hedge is an optimization, never the reason a call failed).
    winner = race.winner or primary
    loser = next((s for s in sides if s is not winner), None)
    if loser is not None:
        _reap_race_loser(loser, winner)
    # Claimed at first token — let the winner finish streaming. Its own bounds
    # (stall / total ceiling / submit backstop) make an unfinished winner
    # unreachable in practice; if it ever happens, fail LOUD with the same
    # TimeoutError shape the un-hedged path would have raised, never a None answer.
    finished = winner.done.wait(backstop)
    error = winner.error
    if not finished and error is None:
        error = TimeoutError(f'warm hedge winner did not finish within {backstop}s')
    if hedge is not None and winner is hedge:
        with _WARM_LOCK:
            _WARM_STATS['hedge_wins'] += 1
    # A duplicate request only truly RACED this call if the hedge got a session; a
    # hedge that never built one (or was reaped mid-connect) is reported honestly
    # as un-hedged, even though the trigger fired and `hedges` counted the attempt.
    raced = hedge is not None and hedge.session is not None
    if raced:
        _log.info('hedge race won by %s (model=%s)', winner.name, model)
    return (winner.result, error, winner.name if raced else None, winner.key, winner.session)


def _warm_shutdown() -> None:
    with _WARM_LOCK:
        sessions = list(_WARM_SESSIONS.values())
        _WARM_SESSIONS.clear()
    for session in sessions:
        session.close()  # close() swallows everything


atexit.register(_warm_shutdown)
