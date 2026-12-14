"""What a gateway billed for one call, read out of its answer as the bytes go past.

The answer is a Chat Completions SSE stream (`data: {…}` lines, its usage on the final chunk)
or one JSON body; the last `usage` seen is the call's. OpenRouter states the price there:
`usage.cost`, plus `usage.cost_details.upstream_inference_cost` on a BYOK key. Reading never
touches the bytes and never raises: what cannot be read is unpriced.
"""

import json
import math

_JSON_CAP = 8 * 1024 * 1024


def _usd(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def billed(usage):
    """USD a `usage` block says the call cost, else None. `cost` is what the account was
    charged; on a bring-your-own-key call (`is_byok`) the upstream provider bills the key's owner
    too (`cost_details.upstream_inference_cost`), so the cost is both, and an unknown upstream
    charge is an unknown cost, never just the fee. Off BYOK that figure is already inside `cost`.
    A bool, NaN/Infinity (which `json.loads` accepts) or a negative number is not a bill."""
    if not isinstance(usage, dict) or not _usd(usage.get('cost')):
        return None
    if usage.get('is_byok') is True:
        details = usage.get('cost_details')
        upstream = details.get('upstream_inference_cost') if isinstance(details, dict) else None
        return usage['cost'] + upstream if _usd(upstream) else None
    return usage['cost']


class UsageTap:
    def __init__(self, content_type: str):
        self.sse = content_type.startswith('text/event-stream')
        self.buf, self.usage, self.broken = b'', None, False
        #: The stream said `[DONE]`: the answer is whole, however late its connection closes.
        self.whole = False

    def feed(self, chunk: bytes) -> None:
        try:
            self.buf += chunk
            if not self.sse:
                self.broken = self.broken or len(self.buf) > _JSON_CAP
                self.buf = b'' if self.broken else self.buf
                return
            *lines, self.buf = self.buf.split(b'\n')
            for line in lines:
                self._line(line)
        except Exception:
            self.broken = True

    def _line(self, line: bytes) -> None:
        if not line.startswith(b'data:'):
            return
        if line[5:].strip() == b'[DONE]':
            self.whole = True
        else:
            self._take(line[5:])

    def _take(self, raw: bytes) -> None:
        try:
            event = json.loads(raw)
        except ValueError:
            return
        if isinstance(event, dict) and isinstance(event.get('usage'), dict):
            self.usage = event['usage']

    def cost(self):
        """USD the last usage seen says the call cost: None when none was, or it is no price."""
        try:
            if self.sse:
                self._line(self.buf)
            elif not self.broken:
                self._take(self.buf)
        except Exception:
            self.broken = True
        return None if self.broken else billed(self.usage)
