"""The models of a provider whose list is looked up live (`providers.py` `live_models`, a
gateway): what it serves now (`listing`), and what this workspace ran work on (`record_use`,
`used`) -- the model picker's suggestions and its "Used before".

The listing is the provider's own public one, read at the registry's fixed address with no key,
kept for `MODELS_TTL_S`; a failed refresh serves the last good list, and with none it answers
`unavailable` -- never an error. Ids are the provider's own (`anthropic/claude-sonnet-4.5`): the
stored id is `<provider>/` + that (`model_catalog_gen.typed`).
"""

from __future__ import annotations

import logging
import re
from contextlib import nullcontext

import httpx
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from . import providers, this_computer
from .model_catalog_gen import NAMESPACE_ID, typed
from .models import WorkspaceModelUse

log = logging.getLogger(__name__)

TIMEOUT_S = 5
MODELS_TTL_S = 15 * 60
#: After a failed read, how long the answer stands before the provider is asked again.
RETRY_S = 60
#: `DevToolsHarness.worker_model`'s length: a stored id is `<provider>/<id>` within it.
STORED_MAX = 100
USED_KEPT = 50
USED_SHOWN = 8


def live(provider: str) -> str:
    """The provider's listing address; '' for one whose models the catalog lists."""
    return (providers.BY_ID.get(provider) or {}).get('live_models') or ''


def valid(provider: str, model: str) -> bool:
    """Whether `model` can be stored as `<provider>/<model>`."""
    return (
        isinstance(model, str)
        and len(model) <= STORED_MAX - len(provider) - 1
        and re.fullmatch(NAMESPACE_ID, model) is not None
    )


def _per_million(price) -> float | None:
    """Dollars per million tokens from the listing's dollars-per-token string; None when the
    provider names no fixed price (a router that picks the model per call)."""
    try:
        value = float(price)
    except (TypeError, ValueError):
        return None
    return round(value * 1_000_000, 4) if value >= 0 else None


def _row(provider: str, raw: dict) -> dict | None:
    """One listed model the picker may offer: it calls tools and answers in text alone (what
    every surface here needs of a model), under an id that can be stored."""
    model = raw.get('id')
    if (
        not valid(provider, model)
        or 'tools' not in (raw.get('supported_parameters') or [])
        or (raw.get('architecture') or {}).get('output_modalities', ['text']) != ['text']
    ):
        return None
    pricing = raw.get('pricing') or {}
    price_in, price_out = _per_million(pricing.get('prompt')), _per_million(pricing.get('completion'))  # fmt: skip
    return {
        'id': model,
        'name': str(raw.get('name') or model),
        'vendor': model.split('/', 1)[0],
        'context': raw.get('context_length') if isinstance(raw.get('context_length'), int) else None,
        'price_in': price_in,
        'price_out': price_out,
        'free': model.endswith(':free') or (price_in == 0 and price_out == 0),
    }  # fmt: skip


def _fetch(provider: str) -> list[dict]:
    resp = httpx.get(live(provider), timeout=TIMEOUT_S, follow_redirects=False)
    resp.raise_for_status()
    rows = sorted(resp.json()['data'], key=lambda r: r.get('created') or 0, reverse=True)
    return [row for raw in rows if (row := _row(provider, raw))]


def listing(provider: str) -> dict:
    """{models: [{id, name, vendor, context, price_in, price_out, free}], source: 'live' (read
    now) | 'cache' (read earlier, `fetched_at`) | 'unavailable', fetched_at}, newest first."""
    fresh, kept = f'providers:models:{provider}', f'providers:models:{provider}:last'
    if (found := cache.get(fresh)) is not None:
        return found
    try:
        found = {'models': _fetch(provider), 'fetched_at': timezone.now().isoformat()}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning('could not read the %s model list (%s)', provider, type(exc).__name__)
        found = cache.get(kept)
        answer = (
            {**found, 'source': 'cache'}
            if found
            else {'models': [], 'source': 'unavailable', 'fetched_at': None}
        )
        cache.set(fresh, answer, RETRY_S)
        return answer
    cache.set(kept, found, None)
    cache.set(fresh, {**found, 'source': 'cache'}, MODELS_TTL_S)
    return {**found, 'source': 'live'}


def listed(model_id: str) -> dict | None:
    """A gateway listing's row for a STORED id (`<provider>/<vendor>/<model>`), or None: not
    a gateway's id, or not listed."""
    found = typed(model_id) if isinstance(model_id, str) else None
    if not found or not live(found[0]):
        return None
    return next((row for row in listing(found[0])['models'] if row['id'] == found[1]), None)


def context(model_id: str) -> int | None:
    """The window a gateway's listing gives a stored id, or None where it does not say."""
    return (listed(model_id) or {}).get('context')


def _uses(workspace, provider: str):
    return WorkspaceModelUse.objects.filter(
        this_computer.scope_q(), workspace=workspace, provider=provider
    )


def record_use(workspace, provider: str, model: str, user=None, owner=None) -> None:
    """Work on `model` (the provider's own id) SUCCEEDED in `workspace`: remember it, newest
    `USED_KEPT` a provider. Work with nobody's name (an agent step) keeps the person who used
    it last. Nothing for a provider the catalog lists or an id that cannot be stored, and never
    an error: the run it follows has already succeeded.

    `owner` is the project or agent the work ran for: on this computer the row is its hosted
    workspace's, whichever one the page shows. None for work the page itself sent (chat)."""
    try:
        if workspace is None or not live(provider) or not valid(provider, model):
            return
        acting = this_computer.acting_for(owner) if owner is not None else nullcontext()
        with acting, transaction.atomic():
            WorkspaceModelUse.objects.update_or_create(
                workspace=workspace,
                cloud_workspace_id=this_computer.tag(),
                provider=provider,
                model=model,
                defaults={
                    'last_used_at': timezone.now(),
                    **({'last_used_by': user} if user else {}),
                },
            )
            old = list(_uses(workspace, provider).values_list('pk', flat=True)[USED_KEPT:])
            if old:
                WorkspaceModelUse.objects.filter(pk__in=old).delete()
    except Exception:
        log.exception('could not record a used model for workspace %s', getattr(workspace, 'pk', None))  # fmt: skip


def record_stored(workspace, model_id: str, user=None, owner=None) -> None:
    """`record_use` for a STORED id (`<provider>/<vendor>/<model>`), as a run carries it."""
    found = typed(model_id) if isinstance(model_id, str) else None
    if found:
        record_use(workspace, *found, user, owner)


def used(workspace, provider: str) -> list[dict]:
    """[{id, last_used_at}]: the newest `USED_SHOWN` models the workspace ran on `provider`."""
    rows = _uses(workspace, provider).values_list('model', 'last_used_at')[:USED_SHOWN]
    return [{'id': model, 'last_used_at': at.isoformat()} for model, at in rows]
