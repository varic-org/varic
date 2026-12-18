"""Reading usage out of a vendor's answer as it streams past, and pricing it.

The tap sees the same bytes the job does and keeps only what it needs: the current partial
line of an SSE stream, or (for a plain JSON answer) the body up to a cap. Shapes read:

  * Anthropic SSE: `message_start` (model, input + cache counts) and `message_delta`
    (cumulative output) -- or the same `usage` block on a non-streamed message;
  * OpenAI Responses: `response.completed`, `response.incomplete` and `response.failed` carry
    `response.usage`, or the body's `usage`;
  * OpenAI Chat Completions: the chunk (or body) with a `usage` block;
  * Gemini: `usageMetadata` (cumulative) and `modelVersion` on each chunk, or the body;
  * OpenRouter: Chat Completions, whose `usage.cost` is what the call cost in USD (plus
    `cost_details.upstream_inference_cost` on a BYOK key).

Priced with what the vendor said it cost, else `llm_core.catalog.pricing` -- the catalog's
rates, cache reads and writes included. An unknown model prices None, never zero; the cap
counts it at `ceiling`. A call whose usage was never read counts at least `floor`.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

from llm_core.catalog import model_catalog_gen, pricing
from llm_core.usage_tap import billed

_JSON_CAP = 8 * 1024 * 1024
_DATED = re.compile(r'-\d{8}$')
_TOP_IN = max(rates[0] for rates in pricing.MODEL_PRICING.values())
_TOP_OUT = max(rates[1] for rates in pricing.MODEL_PRICING.values())
_TOP_READ = max(pricing.MODEL_CACHE_READ_PRICING.values())
_TOP_WRITE = max(pricing.MODEL_CACHE_WRITE_PRICING.values())
_WINDOWS = {m['id']: m.get('context_window') or 0 for m in model_catalog_gen.MODEL_CATALOG}
_TOP_WINDOW = max(_WINDOWS.values())
_RESPONSE_ENDS = ('response.completed', 'response.incomplete', 'response.failed')


class Tap:
    def __init__(self, content_type: str):
        self.sse = content_type.startswith('text/event-stream')
        self.buf = b''
        self.overflow = False
        self.cost = None
        self.u = {
            'model': '',
            'input_tokens': 0,
            'output_tokens': 0,
            'cache_read_tokens': 0,
            'cache_write_tokens': 0,
        }

    def feed(self, chunk: bytes) -> None:
        if not self.sse:
            if len(self.buf) + len(chunk) > _JSON_CAP:
                self.overflow = True
            elif not self.overflow:
                self.buf += chunk
            return
        self.buf += chunk
        *lines, self.buf = self.buf.split(b'\n')
        for line in lines:
            if line.startswith(b'data:'):
                self._event(line[5:].strip())

    def usage(self) -> dict:
        if not self.sse and self.buf and not self.overflow:
            self._event(self.buf)
            self.buf = b''
        return dict(self.u)

    def _event(self, raw: bytes) -> None:
        try:
            event = json.loads(raw)
        except ValueError:
            return
        # Gemini's streamGenerateContent without `alt=sse` answers one JSON array of chunks.
        for one in event if isinstance(event, list) else [event]:
            if isinstance(one, dict):
                self._take(one)

    def _take(self, event: dict) -> None:
        kind = event.get('type')
        if kind == 'message_start':
            self._read(event.get('message') or {})
        elif kind == 'message_delta':
            self._read({'usage': event.get('usage') or {}})
        elif kind in _RESPONSE_ENDS:
            self._read(event.get('response') or {})
        elif 'usageMetadata' in event:
            self._gemini(event)
        elif 'usage' in event or 'model' in event:
            self._read(event)

    def _gemini(self, event: dict) -> None:
        if event.get('modelVersion'):
            self.u['model'] = str(event['modelVersion'])[:100]
        meta = event.get('usageMetadata') or {}
        cached = int(meta.get('cachedContentTokenCount') or 0)
        self.u.update(
            input_tokens=int(meta.get('promptTokenCount') or 0) - cached,
            output_tokens=int(meta.get('candidatesTokenCount') or 0)
            + int(meta.get('thoughtsTokenCount') or 0),
            cache_read_tokens=cached,
        )

    def _read(self, obj: dict) -> None:
        if obj.get('model'):
            self.u['model'] = str(obj['model'])[:100]
        usage = obj.get('usage')
        if not isinstance(usage, dict):
            return
        n = lambda k: int(usage.get(k) or 0)  # noqa: E731
        if 'cost' in usage:  # OpenRouter
            self.cost = billed(usage)
        if 'prompt_tokens' in usage:  # Chat Completions
            details = usage.get('prompt_tokens_details') or {}
            cached = int(details.get('cached_tokens') or 0)
            self.u.update(
                input_tokens=n('prompt_tokens') - cached,
                output_tokens=n('completion_tokens'),
                cache_read_tokens=cached,
            )
        elif 'input_tokens_details' in usage or 'total_tokens' in usage:  # Responses
            details = usage.get('input_tokens_details') or {}
            cached = int(details.get('cached_tokens') or 0)
            self.u.update(
                input_tokens=n('input_tokens') - cached,
                output_tokens=n('output_tokens'),
                cache_read_tokens=cached,
            )
        else:  # Anthropic: counts are disjoint, and message_delta's output is cumulative
            for src, dst in (
                ('input_tokens', 'input_tokens'),
                ('output_tokens', 'output_tokens'),
                ('cache_read_input_tokens', 'cache_read_tokens'),
                ('cache_creation_input_tokens', 'cache_write_tokens'),
            ):
                if src in usage:
                    self.u[dst] = n(src)


def _named(model: str, table):
    # OpenRouter names `openai/gpt-6-luna`, and Claude dotted: `anthropic/claude-sonnet-4.6`.
    bare = model.rpartition('/')[2]
    for name in (model, _DATED.sub('', model), bare, bare.replace('.', '-')):
        if name and name in table:
            return name
    return None


def _rated(model: str):
    return _named(model, pricing.MODEL_PRICING)


def floor(model: str) -> Decimal:
    """The least a call whose usage was never read counts: one full context of its model at its
    input rate. Its bytes say little -- a `previous_response_id` call is billed its whole stored
    context, an image URL a thousand tokens in fifty bytes. An unknown model counts the widest
    context at the dearest rate."""
    rated, known = _rated(model), _named(model, _WINDOWS)
    rate = pricing.MODEL_PRICING[rated][0] if rated else _TOP_IN
    return Decimal(_WINDOWS[known] if known and _WINDOWS[known] else _TOP_WINDOW) * rate / 1_000_000


def price(u: dict, cost=None):
    """USD for one call: `cost` when the vendor returned it, else the catalog's rate, else
    None."""
    if cost is not None:
        return Decimal(str(cost))
    model = _rated(u['model'])
    if model is None:
        return None
    read, write = u['cache_read_tokens'], u['cache_write_tokens']
    return pricing.compute_cost_usd(
        model,
        u['input_tokens'] + read + write,
        u['output_tokens'],
        cached_input_tokens=read,
        cache_write_tokens=write,
    )


_FREE = ('count_tokens', ':countTokens')


def charge(path: str, u: dict, cost, body: bytes, sent_out: int, whole: bool, status: int):
    """What one call counts against a cap. A 2xx call whose usage the tap never read counts
    at `ceiling` on its bytes (~4 per token) and no less than its model's `floor`, and a stream
    the job left early counts its output at no less than its bytes: neither is free."""
    if path.endswith(_FREE) or not 200 <= status < 300:
        return price(u, cost)
    if cost is None and not any(u[k] for k in u if k != 'model'):
        return max(ceiling(len(body) // 4, sent_out // 4), floor(u['model'] or _asked(body)))
    if not whole:
        u = {**u, 'output_tokens': max(u['output_tokens'], sent_out // 4)}
    return price(u, cost)


def _asked(body: bytes) -> str:
    try:
        named = json.loads(body).get('model')
    except (ValueError, AttributeError):
        return ''
    return named if isinstance(named, str) else ''


def ceiling(input_tokens: int, output_tokens: int, read: int = 0, write: int = 0) -> Decimal:
    """What unpriced tokens count as against a cap: the dearest rates the catalog knows, cache
    reads and writes at the dearest CACHE rates (0.1x and 1.25x the dearest input). An
    over-count stops a job early; a zero would let it spend without limit. Reads at the full
    input rate counted a cache-heavy Claude CLI run 10x over: $25 against a sub-$1 bill."""
    return (
        input_tokens * _TOP_IN + read * _TOP_READ + write * _TOP_WRITE + output_tokens * _TOP_OUT
    ) / 1_000_000
