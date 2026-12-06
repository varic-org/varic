"""The thin multi-vendor completion — one POST per provider, owned, not rented.

This is the loop the council recommended for the surfaces where a vendor CLI
contributes nothing (docs/private/ONE_MODEL_LAYER_PLAN.md P3a): classify, extract, preview and
consul are single completions over text, and what they need is not an agent loop but an
HTTP call to the vendor the project actually selected. It lives in llm_core so both
planes run the same code, and it speaks raw HTTP over httpx — already a dependency on
every plane — so owning it adds no package to any image.

DARK BY DEFAULT (the `RUNNABLE_RUNTIMES` precedent, merged dark in #368). Nothing calls
a non-Anthropic vendor until that vendor's wire path has carried a real completion:
`docs/BUILDING_SMART_FEATURES.md` R1 — a MockTransport suite proves the request shape,
and only a real run may be quoted as the feature working. Surfaces gate their non-claude
branch on `enabled_providers()`, which reads `VARIC_HTTP_PROVIDERS` (comma-separated)
and defaults to nothing. Flipping a vendor on is one env var AFTER its proof run —
never a code change, never before.

Base URLs are env-overridable for two reasons that will outlive this file: a hermetic
test points them at a MockTransport, and LOCAL_MODELS_PLAN L14's hosted/open-weight
future is exactly this seam with a different URL.
"""

from ..catalog.model_catalog_gen import typed
from . import base as _base
from .base import (  # noqa: F401  (this module is the public face of these)
    CompletionResult,
    SpentThinking,
    VendorRefused,
)
from .registry import (  # noqa: F401  (same: `vendor_complete.enabled_providers` is the API)
    PROVIDERS,
    REGISTRY,
    enabled_providers,
    http_surfaces,
)


def wire_model(provider, model):
    """The id `provider` itself knows `model` by: its OWN typed prefix taken off, once.

    Another vendor's name at the head is part of the id. A gateway's `anthropic/claude-x`
    is that gateway's model, not Anthropic's `claude-x`: `openrouter/anthropic/claude-x`
    reaches OpenRouter as `anthropic/claude-x`, and so does a bare `anthropic/claude-x`
    handed to it (the form an agent holds)."""
    found = typed(model)
    return found[1] if found and found[0] == provider else model


def complete(
    provider,
    model,
    api_key,
    prompt,
    *,
    system='',
    max_tokens=1024,
    timeout=120.0,
    transport=None,
    json_schema=None,
    base_url=None,
    effort='',
):
    """One completion on the named vendor, or a `VendorRefused` that says why not.

    `effort` is the SURFACE's thinking level (`llm_core.effort`), rendered by each vendor
    into whatever its wire takes, and nothing where the wire takes nothing.

    `transport` is an httpx transport for the hermetic suite; production passes none.
    `base_url` points THIS call at a different host than the vendor's default — the
    project's own server for `endpoint`, an enterprise gateway for any other vendor.
    The caller resolves provider/model/credential first — this function spends exactly
    what it is handed and second-guesses nothing (the pin gate's job stays the gate's).
    """
    if provider not in PROVIDERS:
        raise VendorRefused(
            provider or '(none)',
            f'No HTTP completion path exists for {provider!r} — '
            f'the shipped vendors are {", ".join(sorted(PROVIDERS))}.',
        )
    # Only a vendor whose target is the PROJECT'S may be redirected per call. A fixed
    # vendor's host is an install-level fact and already has a lever — the `(env var,
    # default)` row in base._BASE_URLS — so an unguarded per-call override on those adds
    # nothing and quietly widens the seam: `urlguard` vets the address on the way INTO
    # storage, and nothing vets it here, so an ungated override is an unvetted egress the
    # moment any caller passes one. Refusing loudly rather than ignoring it, because a
    # caller that passed a host and had it dropped would debug the server, not the call.
    base_url = _base.pass_route(provider, api_key, base_url)
    if base_url and not REGISTRY[provider].can('endpoint-target') and not _base.is_relay(base_url):
        raise VendorRefused(
            provider,
            f'{_base._who(provider)} runs at a fixed address and cannot be pointed somewhere else '
            f'per call — set its base URL for this install instead.',
        )
    # A CAPABILITY, never a name. A vendor that can answer without a credential declares
    # `keyless` in its registry row; writing `if provider == 'endpoint'` here is the
    # dispatch table growing back, and test_registry_contract's AST walk fails it.
    if not api_key and not REGISTRY[provider].can('keyless'):
        raise VendorRefused(
            provider,
            f'This project has no {_base._who(provider)} credential connected — '
            f'connect one in Settings → AI providers and retry.',
        )
    fn = REGISTRY[provider].complete
    result = fn(
        wire_model(provider, model),
        api_key,
        system,
        prompt,
        max_tokens,
        timeout,
        transport,
        json_schema,
        base_url,
        effort,
    )
    # HERE, not on each wire: a spent budget with nothing written is the same non-answer in
    # every vendor's spelling of "ran out" (D2), and only the facade sees all of them.
    _base.spent_thinking(provider, result.stop_reason, result.text, [], max_tokens)
    return result
