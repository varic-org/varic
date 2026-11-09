"""Driving one tool-free completion off the SDK stream, and the async→sync bridge.

Split out of agent_sdk.py (500-line file-size ratchet). `_drive_completion` is the
stall/total-timeout loop that pumps a ClaudeSDKClient stream into (text, tokens,
events); `_run_coro_blocking` is the worker-thread bridge that lets a sync caller
await it; `WarmStreamDesync` is what a warm session raises when the stream comes
back on the wrong session id.

The two timeout knobs are read through `sdk` (never imported by value): the suite
rebinds `agent_sdk.COMPLETION_STALL_S` / `agent_sdk.COMPLETION_TOTAL_S` per test,
and a by-value import would freeze them at import time and leave those tests green
while pinning nothing.
"""

import logging
import threading
import time

from ...runtime.scrub import _TOKEN_RE
from .auth import AUTH_EXPIRED_MESSAGE, AuthExpired, detect_auth_failure
from .ns import sdk
from .result import raise_if_errored, usage_tokens

_log = logging.getLogger('orchestrator.agent_sdk')


def _run_coro_blocking(coro_factory):
    """Run an async coroutine to completion in a worker thread and return its
    result (or re-raise its exception). The thread isolates the new event loop
    from any loop already running in the host process — both chat (sync FastAPI
    generators) and extract drive the async SDK through this one bridge (DRY)."""
    import asyncio

    result_box = {}
    err_box = {}

    def _thread():
        try:
            result_box['result'] = asyncio.run(coro_factory())
        except Exception as exc:  # noqa: BLE001 — surfaced to caller below
            err_box['err'] = exc

    t = threading.Thread(target=_thread, daemon=True)
    t.start()
    # Generous cap over even the completion total ceiling — this join can only outlast
    # the coroutine's own bounds when the event loop itself is wedged (e.g. stuck in C).
    # The daemon thread is abandoned, never joined forever (FB-14).
    join_cap = sdk.COMPLETION_TOTAL_S + 300
    t.join(join_cap)
    if t.is_alive():
        _log.warning('LLM worker thread still alive after %ds — abandoning the wait', join_cap)
        raise TimeoutError(f'LLM call did not finish within {join_cap}s')
    if 'err' in err_box:
        raise err_box['err']
    return result_box['result']


class WarmStreamDesync(RuntimeError):
    """A warm session's stream returned a turn that doesn't belong to the query we
    sent (stale buffered fragments after a subprocess disturbance — confirmed live
    on the northwind accuracy run: three consecutive 74-char ghosts, no exception,
    so no eviction fired and the edits scored fake no-ops). Raised only on the
    warm path; infra-shaped, so the caller evicts + falls back cold exactly once.
    The message is static — never embeds stream content."""


async def _drive_completion(client, send, model, on_progress, expected_session_id=None):
    """The ONE stall/receive loop under run_completion — the cold per-call path and
    the warm resident session both run THIS loop, so trip flavors, progress
    accounting, and log lines cannot drift between them. `send` performs the path's
    connect-and/or-query and runs under the same stall bound as the first receive
    (a wedge during spawn/connect/send must trip too — R29). Teardown is the
    CALLER's job: cold disconnects per call, warm keeps the client resident.
    expected_session_id (warm only): the session's OWN CLI-assigned conversation id,
    learned from its first ResultMessage. Every later ResultMessage must carry that
    same id — a change means the stream no longer belongs to our conversation (the
    subprocess was replaced underneath us / streams crossed), which is a poisoned
    stream (WarmStreamDesync), never a silently returned stale turn.
    NOT the per-query uuid we pass to query(): the CLI assigns its own conversation
    id and does NOT echo ours, so comparing against the sent uuid mismatched on
    EVERY call and silently degraded every warm call into a cold fallback (measured:
    G4 soak reported hits=0 / cold_fallbacks=101 while looking green). Cold passes
    None (a fresh single-conversation client per call).
    Returns (text, tokens_input, tokens_output, started, events, output_chars)."""
    import asyncio

    from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

    pieces = []
    tokens = {'input': None, 'output': None}
    stall_s = sdk.COMPLETION_STALL_S
    total_s = sdk.COMPLETION_TOTAL_S
    started = time.monotonic()
    last_progress = started
    last_trace = started
    events = 0
    partial_chars = 0
    seen_sid = None  # the CLI's own conversation id, learned from the first ResultMessage
    cli_error = None  # the API's refusal, which the CLI hands back as text (`raise_if_errored`)

    def _output_chars():
        # Partials and the final assembled AssistantMessage carry the SAME chars —
        # max() reports honest output size without double-counting either shape.
        return max(partial_chars, sum(len(p) for p in pieces))

    def _trip(flavor):
        # One WARNING naming WHICH bound tripped: no-progress vs total-ceiling vs mute.
        _log.warning(
            'completion timeout (model=%s, bound=%s): %.0fs elapsed, %d events, %d output chars',
            model,
            flavor,
            time.monotonic() - started,
            events,
            _output_chars(),
        )
        if flavor == 'total-ceiling':
            return TimeoutError(f'preview completion exceeded the total ceiling ({total_s}s)')
        return TimeoutError(f'preview completion stalled — no output progress for {stall_s}s')

    _log.info('completion start (model=%s)', model)
    # Connect + query under the stall bound — a wedge during subprocess
    # spawn/connect must trip too (R29: a preview can never silently hang).
    try:
        await asyncio.wait_for(send(), timeout=stall_s)
    except TimeoutError:
        raise _trip('mute') from None
    # PROGRESS detector, NOT a duration cap and NOT an any-event detector: only
    # accumulated output (text/thinking chars) re-arms the clock. Bookkeeping
    # events (init, pings, the CLI's API-retry churn) keep the stream "moving"
    # while producing nothing — FB-14's 7-min hang — so they no longer count.
    # The receive-level wait_for keeps a fully MUTE stream tripping at the same
    # bound; the deadline check catches the chatty-but-barren one.
    it = client.receive_response().__aiter__()
    while True:
        now = time.monotonic()
        if now - started > total_s:
            raise _trip('total-ceiling')
        if now - last_progress > stall_s:
            raise _trip('no-progress')
        wait = min(stall_s - (now - last_progress), total_s - (now - started))
        try:
            message = await asyncio.wait_for(it.__anext__(), timeout=wait)
        except StopAsyncIteration:
            break
        except TimeoutError:
            if time.monotonic() - started > total_s:
                raise _trip('total-ceiling') from None
            raise _trip('mute' if events == 0 else 'no-progress') from None
        events += 1
        new_chars = 0
        if isinstance(message, AssistantMessage) and message.error:
            cli_error = message.error
        elif isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock) and block.text:
                    pieces.append(block.text)
                    new_chars += len(block.text)
        elif isinstance(message, ResultMessage):
            got_sid = getattr(message, 'session_id', None)
            if got_sid:
                seen_sid = got_sid  # reported back so the session can learn/compare it
            if expected_session_id and got_sid and got_sid != expected_session_id:
                raise WarmStreamDesync(
                    'warm session returned a result for a different '
                    'conversation id — poisoned stream, evicting'
                )
            # Same seam as the agentic turn path (sdk_result.usage_tokens): input is
            # the sum of the plain and CACHED counters, not `input_tokens` alone.
            # This path's return tuple has no slot for the cache-read subtotal, so
            # the cached part bills at the FULL input rate here — over-billing, which
            # llm/pricing already calls the honest direction when the rate is unknown.
            tokens['input'], tokens['output'], _ = usage_tokens(getattr(message, 'usage', None))
            raise_if_errored(message, cli_error)
        else:
            # StreamEvent partial (duck-typed — `.event` is the raw API event):
            # only content_block_delta text/thinking chars count as progress.
            ev = getattr(message, 'event', None)
            if isinstance(ev, dict) and ev.get('type') == 'content_block_delta':
                delta = ev.get('delta') or {}
                new_chars = len(delta.get('text') or '') + len(delta.get('thinking') or '')
                partial_chars += new_chars
        if new_chars:
            last_progress = time.monotonic()
            if on_progress is not None:
                on_progress(last_progress - started, _output_chars())
        if time.monotonic() - last_trace >= sdk._COMPLETION_TRACE_S:
            last_trace = time.monotonic()
            _log.info(
                'completion progress (model=%s): %.0fs elapsed, %d events, %d output chars',
                model,
                last_trace - started,
                events,
                _output_chars(),
            )
    text = ''.join(pieces)
    if detect_auth_failure(text):
        # The turn "succeeded" and the answer IS a 401. Fail here, at the layer that
        # can still tell what happened — not three layers up at the JSON parser, which
        # can only report that the bytes weren't JSON. The reply body goes to the LOCAL
        # log (scrubbed) so a developer keeps the real reason; the raised message is
        # authored copy only, exactly like the sanitize_error / log_detail split.
        # `log_detail`'s policy, not `scrub_text`'s: token SHAPES go, the SENTENCE
        # stays. scrub_text applies the leaky-WORD list, and this body says "OAuth
        # access token has expired" — so it would cut everything after the first colon
        # and leave the log reading "Failed to authenticate. API Error: [redacted]",
        # which is the same reason-hiding that made this class of failure invisible in
        # the first place.
        _log.warning(
            'completion returned an AUTH FAILURE instead of an answer (model=%s): %s',
            model,
            _TOKEN_RE.sub('[redacted]', text[:300]),
        )
        raise AuthExpired(AUTH_EXPIRED_MESSAGE)
    return (text, tokens['input'], tokens['output'], started, events, _output_chars(), seen_sid)
