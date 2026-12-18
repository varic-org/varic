"""A model call sent again when it failed in transit (a `Blip`), before any caller sees it.

WHY: 2026-12-17, a setup run on OpenRouter made 22 good calls in 13 minutes, then one answer
broke off with "no reason given" and the whole run ended. A blip on the far end is not a
refusal; the same request a few seconds later is usually answered.

Safe to resend because a call is whole: the wires assemble a streamed answer before returning
it, so nothing of a failed attempt reached a caller, a live view or a transcript. Every other
refusal (a key, credit, a model the vendor will not serve, the ceiling) raises at once, and
so does the caller's Stop, heard during the wait as it is during an answer.
"""

import logging
import random
import time

from .base import Blip, _who
from .sse import _STOP, STOPPED, StreamStopped

_log = logging.getLogger(__name__)

#: The wait before each resend; a `Blip` earns at most this many.
BACKOFF_S = (2.0, 8.0)


def resent(provider, timeout, call):
    """`call(seconds left)`, sent again on a `Blip` as many times as it earns, waiting
    `BACKOFF_S`. `timeout` stays the ceiling for the whole call: a resend gets what is left
    of it, and none is sent when the wait would spend it."""
    deadline = time.monotonic() + timeout
    attempt = 1
    while True:
        try:
            return call(deadline - time.monotonic())
        except Blip as exc:
            wait = BACKOFF_S[min(attempt, len(BACKOFF_S)) - 1] * random.uniform(0.75, 1.25)
            if attempt > min(exc.retries, len(BACKOFF_S)) or time.monotonic() + wait >= deadline:
                raise
            _log.warning(
                '%s call failed on attempt %d, sending it again in %.1f s: %s',
                _who(provider), attempt, wait, exc,
            )  # fmt: skip
            stop = _STOP.get()
            if stop is None:
                time.sleep(wait)
            elif stop.wait(wait):
                raise StreamStopped(provider, STOPPED) from exc
            attempt += 1
