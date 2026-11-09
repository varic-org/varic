"""The anthropic wire: one completion, one tool round.

Everything this repo knows about anthropic's HTTP quirks lives here and nowhere
else. Add a vendor by writing this file and adding a row to registry.py.

The Messages request/reply shape itself moved to `base._messages_*` when `endpoint`
arrived: that shape is a PROTOCOL several self-hosted servers speak, not an anthropic
quirk. What stays here is what is genuinely anthropic's — its host and its `x-api-key`
header.
"""

from ..catalog import model_catalog_gen as _catalog
from .base import _base_url
from .wire_messages import _messages_complete, _messages_round

#: The only version this repo has ever sent, and the one every Anthropic-compatible
#: server keys off. Named once so the two entry points cannot drift.
_VERSION = '2023-06-01'


def _thinking(model, effort):
    """What this wire takes for a surface's effort — DATA-DRIVEN off the catalog row, never
    a version parse (ledger D10). A `thinking-toggle` row takes adaptive thinking + the
    effort; a `thinking-always` row (Fable) takes the effort alone — an explicit thinking
    config is a 400 there; a row with no ladder (Haiku 4.5) takes nothing. `budget_tokens`
    is deprecated on 4.6 and a 400 on 4.7+, so it is never sent. No effort, no keys: the
    request is byte-identical to before, which the cache tests pin."""
    if not effort or effort not in _catalog.reasoning_levels(model):
        return {}
    caps = _catalog.capabilities(model)
    if 'thinking-toggle' in caps:
        return {'thinking': {'type': 'adaptive'}, 'output_config': {'effort': effort}}
    if 'thinking-always' in caps:
        return {'output_config': {'effort': effort}}
    return {}


def _complete_anthropic(
    model,
    api_key,
    system,
    prompt,
    max_tokens,
    timeout,
    transport,
    json_schema=None,
    base_url=None,
    effort='',
):
    return _messages_complete(
        'anthropic',
        _base_url('anthropic', base_url),
        {'x-api-key': api_key, 'anthropic-version': _VERSION},
        model,
        system,
        prompt,
        max_tokens,
        timeout,
        transport,
        json_schema,
        extra=_thinking(model, effort),
    )


def _round_anthropic(
    model,
    api_key,
    messages,
    tools,
    system,
    max_tokens,
    timeout,
    transport,
    base_url=None,
    effort='',
):
    return _messages_round(
        'anthropic',
        _base_url('anthropic', base_url),
        {'x-api-key': api_key, 'anthropic-version': _VERSION},
        model,
        messages,
        tools,
        system,
        max_tokens,
        timeout,
        transport,
        extra=_thinking(model, effort),
    )
