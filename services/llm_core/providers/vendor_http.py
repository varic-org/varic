"""The one place a plane constructs a vendor HTTP client.

Before this module, the cloud backend built `anthropic.Anthropic(...)` in twelve places
across nine files, and every one of the 2026-09-04 parity audit's wrong-vendor-spend
findings lived next to one of them: a constructor everyone calls directly is a seam
nobody can gate. The twelve now come here, and a source-scan test on the cloud side
(`devtools/test_no_direct_vendor_clients.py`) keeps the count at zero.

P2 is deliberately Anthropic-only and like-for-like: same client class, same arguments,
byte-identical behaviour on the path that carries all current traffic. P3a grows this
module into the provider dispatch (`complete()` over Anthropic/OpenAI/Google HTTP) that
lets the loop-free cloud surfaces run the vendor the project actually selected — which
is why this file lives in llm_core and not in the backend: the dispatch must be the
same code on every plane, or the planes drift exactly the way they did last time.

The `anthropic` SDK is imported lazily so llm_core stays importable on a host that
never calls a vendor over HTTP (the runner's CLI paths, a desktop bundle without the
package). A missing SDK surfaces on first use, at the call site that needs it.
"""

import logging
import queue
import threading
from types import SimpleNamespace


def anthropic_client(api_key, *, timeout=None, max_retries=None, base_url=None):
    """Construct the Anthropic HTTP client every cloud surface used to build inline.

    Keyword arguments mirror the constructor's own; only the ones a call site passed
    before the swap are forwarded, so the twelve migrated sites behave byte-identically
    (`api_core_credentials` passes `timeout`, `extension_model` passes `max_retries`,
    the other ten pass neither).
    """
    import anthropic  # lazy: see module docstring

    # The SDK reads ANTHROPIC_API_KEY from this process's environment when handed none, and
    # that key is the operator's: it never pays for a caller's request (R577).
    if not str(api_key or '').strip():
        raise ValueError('no Anthropic key was handed over; the environment is never read')
    from .base import pass_route

    base_url = pass_route('anthropic', api_key, base_url)
    kwargs = {'api_key': api_key}
    if timeout is not None:
        kwargs['timeout'] = timeout
    if max_retries is not None:
        kwargs['max_retries'] = max_retries
    if base_url:  # Varic's model proxy, for a pass
        kwargs['base_url'] = base_url
    return anthropic.Anthropic(**kwargs)


#: The read timeout a tool round names for itself: ten minutes, the SDK's own default.
LONG_REQUEST_TIMEOUT_S = 600.0

_log = logging.getLogger(__name__)


def log_cache(provider, model, result):
    """One INFO line per call whose wire reported prompt-cache counts — the proof a loop's
    rounds are re-reading their prefix rather than paying full input price each time."""
    if result.cache_read is None and result.cache_write is None:
        return
    _log.info(
        'prompt cache %s %s: read=%s write=%s uncached=%s',
        provider, model, result.cache_read, result.cache_write, result.input_tokens,
    )  # fmt: skip


#: The prompt-cache breakpoint: `ephemeral` with no `ttl` is the 5-minute entry, refreshed
#: by every read. A tool loop's rounds arrive seconds apart, so the 1h entry would only
#: double the write price.
CACHE_CONTROL = {'type': 'ephemeral'}


def cached_prefix(system, tools=None):
    """The stable prefix of an Anthropic request with its breakpoints placed: `system` as
    one text block carrying the marker, `tools` with the marker on its LAST definition.

    The API hashes `tools` then `system` then `messages`, and a marker caches everything
    before it, so these two land where the expensive repeated part ends — one loop's
    rounds and the next mention's step re-read them instead of paying full price. The
    marker is ignored below the model's minimum prefix (1024 tokens on Sonnet/Opus 4.8,
    4096 on Haiku 4.5 and Opus 4.6) with no charge either way, so a short prompt is not
    made worse. Copies every tool dict: a marker written onto a runtime's own dict would
    follow a withdrawn tool and double up on the next offer. `tools=None` sends no key at
    all — the tool-free request is tuned and must not change shape; `[]` is sent bare.
    """
    out = {}
    if system:
        out['system'] = [{'type': 'text', 'text': system, 'cache_control': dict(CACHE_CONTROL)}]
    if tools is not None:
        tools = [dict(t) for t in tools]
        if tools:
            tools[-1]['cache_control'] = dict(CACHE_CONTROL)
        out['tools'] = tools
    return out


def create_message(client, *, provider='anthropic', source=None, **kwargs):
    """`stream_message(client, **kwargs)`, with the vendor's own refusals NAMED.

    THE SEAM THE SDK PATH NEVER HAD. A vendor reached over raw HTTP goes through
    `base._refuse_http`, so an openai or google key that is rejected, rate-limited or out
    of credit fails its node with a sentence a person can act on. Anthropic is reached
    through its SDK instead, which raises `APIStatusError` — an ordinary `Exception` that
    every caller's degrade path swallowed. The result was the asymmetry that produced the
    2026-09-14 Slack run: the same failure that FAILS loudly on one vendor settled green
    and silent on another, purely because of which client made the call. This puts the two
    paths back on the same footing rather than giving Anthropic special treatment.

    Only what `refuse_sdk` can confidently name is raised as a refusal; everything else is
    re-raised unchanged, so an unrecognised or transient error keeps whatever degrade the
    caller already had.

    `source` names the credential being spent, for the one refusal where that changes the
    advice — see `refuse_sdk`. Optional, so no existing caller has to know about it.
    """
    from .base import refuse_sdk

    try:
        return stream_message(client, **kwargs)
    except Exception as exc:
        refusal = refuse_sdk(provider, exc, source=source)
        if refusal is not None:
            raise refusal from exc
        raise


def stream_message(client, **kwargs):
    """One Messages reply, read as it is written so the caller's Stop (`sse.stop_on`) ends
    it mid-answer: the whole message, or `StreamStopped`.

    The SDK's stream is read on a daemon thread, which closes it at the first event after
    the Stop; the waiting side leaves within `sse.TICK_S` whatever the server is doing. A
    stopped answer carries what its stream had counted (`StreamStopped.spent`): the input
    counts its first event reports, and no output count, which only the last event holds.
    """
    from . import sse

    out: queue.Queue = queue.Queue()
    hung_up = threading.Event()

    def pump():
        try:
            with client.messages.stream(**kwargs) as stream:
                for event in stream:
                    if hung_up.is_set():
                        return
                    if getattr(event, 'type', '') == 'message_start':
                        out.put(('start', event.message))
                out.put(('done', stream.get_final_message()))
        except BaseException as exc:  # noqa: BLE001 -- handed to the waiting thread to raise
            out.put(('error', exc))

    threading.Thread(target=pump, daemon=True, name='model-stream').start()
    stop, started = sse.stop_event(), None
    try:
        while True:
            if stop is not None and stop.is_set():
                started = _first_event(out, started)
                stopped = sse.StreamStopped('anthropic', sse.STOPPED)
                stopped.spent = _spent(started)
                raise stopped
            try:
                kind, item = out.get(timeout=sse.TICK_S)
            except queue.Empty:
                continue
            if kind == 'error':
                raise item
            if kind == 'done':
                return item
            started = item
    finally:
        hung_up.set()


def _first_event(out, started):
    """The first event's message, if the stream had already handed it over."""
    while started is None:
        try:
            kind, item = out.get_nowait()
        except queue.Empty:
            break
        if kind == 'start':
            started = item
    return started


def _spent(started):
    """A reply left mid-answer, as far as its first event counted it."""
    usage = getattr(started, 'usage', None)
    if usage is None:
        return None
    counted = {
        name: getattr(usage, name, None)
        for name in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
    }
    return SimpleNamespace(usage=SimpleNamespace(**counted, output_tokens=None))
