"""One tool-use ROUND on any vendor, over raw HTTP — the owned agentic loop's engine.

The council's standing recommendation (owned loop over rented CLI) turned out to be
half-built already: cloud chat has driven its own tool loop against the project clone
since the beginning — Anthropic-only. This module is the other half: the same round,
speakable to openai and google, so every surface that owns a loop (cloud chat, the
workflow agent, and the local plane's Plan/Review reads on vendor dialects) runs the
vendor the project selected instead of refusing or degrading.

SHAPES. The canonical tool definition is the Anthropic one the repo already writes
(`name` / `description` / `input_schema`) and the canonical transcript is Anthropic
messages (content blocks, `tool_use` / `tool_result`). Each vendor function translates
to its own wire format and translates the answer back, so CALLERS never see a vendor
shape — one loop body serves three vendors.

The caller owns the loop: call `tool_round`, execute the returned `tool_calls`
yourself (that is where the checkout, the reader and the narrowed allowlist live),
append `assistant_blocks(...)` + `tool_results_message(...)` to the transcript, and
call again. `stop_reason == 'tool_use'` means the model wants tools; anything else is
the final answer.

Every vendor in `vendor_complete.HTTP_VENDORS` is served; no vendor path is claimed
working without a real run recorded first.
"""

from .. import budget as _budget
from . import base as _base
from . import vendor_complete as _vc
from .base import RoundResult, VendorRefused  # noqa: F401  (the public face)
from .registry import PROVIDERS, REGISTRY
from .resend import resent
from .sse import (  # noqa: F401  (the public face: a caller's Stop)
    StreamStopped,
    check_stop,
    stop_event,
    stop_on,
)
from .vendor_http import log_cache


def assistant_blocks(result):
    """The canonical assistant message for a round that called tools."""
    blocks = []
    if result.text:
        blocks.append({'type': 'text', 'text': result.text})
    for call in result.tool_calls:
        block = {'type': 'tool_use', 'id': call['id'], 'name': call['name'], 'input': call['input']}
        if call.get('_thought_signature'):
            block['_thought_signature'] = call['_thought_signature']
        blocks.append(block)
    return {'role': 'assistant', 'content': blocks}


def tool_results_message(results):
    """The canonical user message carrying tool outputs: [(tool_use_id, content_str)]."""
    return {
        'role': 'user',
        'content': [
            {'type': 'tool_result', 'tool_use_id': tid, 'content': content}
            for tid, content in results
        ],
    }


def wrote_nothing(result):
    """No text and no call: not an answer, so never one to save. A spent budget raises
    `SpentThinking` in `tool_round` first; this is the thinker that stopped on its own."""
    return not (result.text or '').strip() and not result.tool_calls


def ask_for_the_answer(messages):
    """`NUDGE_ANSWER` folded into the transcript's last (user) message: no second user turn in
    a row (google refuses one) and no empty assistant turn (Anthropic refuses an empty block)."""
    last = messages[-1]
    content = last['content']
    blocks = list(content) if isinstance(content, list) else [{'type': 'text', 'text': content}]
    messages[-1] = {**last, 'content': [*blocks, {'type': 'text', 'text': _budget.NUDGE_ANSWER}]}
    return messages[-1]


def nothing_returned(provider):
    """The refusal for a turn that wrote nothing even when asked again."""
    return VendorRefused(provider, _budget.NOTHING_RETURNED.format(who=_base._who(provider)))


def tool_round(
    provider,
    model,
    api_key,
    messages,
    tools,
    *,
    system='',
    max_tokens=4096,
    timeout=180.0,
    transport=None,
    base_url=None,
    effort='',
):
    """One round: canonical messages + tools in, RoundResult out, or VendorRefused.

    `effort` is the SURFACE's thinking level (`llm_core.effort`), rendered by each vendor
    into whatever its wire takes, and nothing where the wire takes nothing.

    `base_url` points THIS round at the project's own server, and only a vendor declaring
    `endpoint-target` may be pointed at all — see the completion leg for why."""
    if provider not in PROVIDERS:
        raise _vc.VendorRefused(
            provider or '(none)',
            f'No tool-loop path exists for {provider!r} — '
            f'the shipped vendors are {", ".join(sorted(PROVIDERS))}.',
        )
    base_url = _base.pass_route(provider, api_key, base_url)
    if base_url and not REGISTRY[provider].can('endpoint-target') and not _base.is_relay(base_url):
        raise _vc.VendorRefused(
            provider,
            f'{_base._who(provider)} runs at a fixed address and cannot be pointed somewhere else '
            f'per call — set its base URL for this install instead.',
        )
    # Same rule as the completion leg: `keyless` is declared in the registry row, so a
    # server started without a key is a supported case and nothing here names a vendor.
    if not api_key and not REGISTRY[provider].can('keyless'):
        raise _vc.VendorRefused(
            provider,
            f'This project has no {_base._who(provider)} credential connected — '
            f'connect one in Settings → AI providers and retry.',
        )
    fn = REGISTRY[provider].tool_round
    model = _vc.wire_model(provider, model)
    result = resent(provider, timeout, lambda left: fn(
        model, api_key, messages, tools, system, max_tokens, left, transport, base_url, effort
    ))  # fmt: skip
    # HERE, not on each wire: a spent budget with nothing written is the same non-answer in
    # every vendor's spelling of "ran out" (D2), and only the facade sees all of them.
    _base.spent_thinking(provider, result.stop_reason, result.text, result.tool_calls, max_tokens)
    log_cache(provider, model, result)
    return result


# ── anthropic: the canonical shape IS the wire shape ─────────────────────────────


# ── openai: function calling ─────────────────────────────────────────────────────


# ── google: functionDeclarations ────────────────────────────────────────────────
