"""The first connect chooses the model: a provider or a server connected where that holder has
no model yet sets one. A project's own connect sets `Project.model`; a workspace's sets
`Workspace.model`. A model someone set is never replaced, and removing what it runs on leaves
it as is.

What: a key or sign-in -> the provider's first model in the catalog's order (no vendor first);
a server -> the model its saved Test passed, else its first model that passed; a gateway lists
no model of its own, so nothing is picked for one.
"""

from __future__ import annotations

from . import model_catalog_gen as catalog
from . import providers


def _vendor(provider: str) -> str:
    """A sign-in ('subscription', 'chatgpt') pays for the models of the provider it belongs to."""
    if provider not in providers.PERSONAL:
        return provider
    return next(
        p['id'] for p in providers.REGISTRY if any(m['kind'] == provider for m in p['methods'])
    )


def model_for(provider: str, endpoint: dict | None = None, tested: str = '') -> str:
    """The model id a first connect of `provider` chooses, '' for nothing runnable."""
    from credentials_core.checks import readiness

    if provider == catalog.ENDPOINT_PROVIDER:
        stored = endpoint or {}
        names = [tested] if tested else []
        names += [m for m in stored.get('models') or [] if m != tested]
        picked = next((n for n in names if n and readiness.selectable(stored, n)), '')
        return f'{catalog.ENDPOINT_PREFIX}{picked}' if picked else ''
    rows = catalog.models_for_provider(_vendor(provider))
    return rows[0]['id'] if rows else ''


def after_connect(provider: str, *, project=None, workspace=None, endpoint=None, tested=''):
    """Set the holder's model on what was just connected, when it has none."""
    holder = project if project is not None else workspace
    if holder is None or (holder.model or '').strip():
        return
    model = model_for(provider, endpoint, tested)
    if model:
        holder.model = model
        holder.save(update_fields=['model'])
