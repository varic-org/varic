"""Which model a piece of real work runs on, for WHATEVER provider the project connected.

One rule for every vendor, so no caller hard-codes a model or a vendor: work that reads a
repository and acts on it starts on the provider's MIDDLE tier, and moves to that same
provider's BEST tier when it keeps failing. Never the cheap tier -- that is for side work
(a classifier, a gate) -- and never another vendor's model: stepping up is not a licence to
spend a credential the owner did not choose.

The tiers are catalog data (`model_catalog.json`), so a new vendor is a row there and nothing
here. A project on its own endpoint (`endpoint/<model>`) has the one model it named: that is
the start, and there is nothing to step up to.
"""

from __future__ import annotations

from . import model_catalog_gen as _catalog


def ladder(role: str, connected_providers=None) -> tuple[str, str]:
    """`(start, stronger)` for an internal ROLE on this project's providers. `stronger` is ''
    when the start is already the provider's best, or the catalog names nothing better."""
    start = _catalog.model_for(role, connected_providers)
    return start, stronger(start)


def stronger(model: str) -> str:
    """The same provider's best model, or '' when `model` is it, is the project's own
    endpoint model, or is one the catalog does not know."""
    provider = _catalog.provider_for(model or '')
    if not provider or provider == 'endpoint':
        return ''
    best = _catalog.model_for_tier('best', provider) or ''
    return best if best and best != model else ''
