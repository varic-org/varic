"""Harness resolution — tier, effort and provider re-pointing.

`api.py` re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from credentials_core.checks import readiness

# Harnesses are user-configurable model bundles. Built-ins are read-only; customs belong to
# their owner. The only model ids one may name come from the generated catalog module.
from .. import api
from ..harness import resolve as harness_resolve
from ..model_catalog_gen import ENDPOINT_PROVIDER as _ENDPOINT
from ..model_catalog_gen import SELECTABLE as _CATALOG_SELECTABLE
from ..model_catalog_gen import model_for as _catalog_model_for
from ..model_catalog_gen import provider_for as _catalog_provider_for
from ..model_catalog_gen import reasoning_levels as _catalog_reasoning_levels
from ..models import DevToolsHarness
from ..utility_llm import NO_AI

#: The refusal for a project whose AI is nothing. Said by name; nothing is chosen in its place.
NO_MODEL = NO_AI


def _harness_models(cfg) -> list:
    """Every model a resolved harness names: worker, review and each per-persona pin."""
    agents = dict((cfg or {}).get('agent_models') or {})
    named = [(cfg or {}).get('worker_model'), (cfg or {}).get('review_model'), *agents.values()]
    return [m for m in named if m]


def _harness_providers(project, override=None) -> set:
    """Providers the RESOLVED harness actually needs — worker, review, and every
    per-persona pin, each read off its model's own row (`endpoint/<name>` is the project's
    server). An id no catalog row names adds nothing, and no harness at all is the empty
    set: nothing selected is never read as Claude.

    `override` mirrors _harness_config's: the gate judges the harness asked about."""
    cfg = api._harness_config(project, override=override)
    return {p for p in map(_catalog_provider_for, _harness_models(cfg)) if p}


def _endpoint_held(model_id) -> bool:
    return _catalog_provider_for(model_id or '') == _ENDPOINT


def _endpoint_ready(project, harness_override=None) -> bool:
    """A model server as a credential: every model the harness names is on a connected server
    where it passed Test server (`credentials_core.checks.readiness`, D2)."""
    from ..credresolve import pick_server, servers_for

    cfg = api._harness_config(project, override=harness_override)
    held = [m for m in _harness_models(cfg) if _endpoint_held(m)]
    # Each model on the server that serves it (its own, its workspace's or the team's): the
    # servers read once, the one rule picks (`credresolve.pick_server`).
    listed = [s for s, _ in servers_for(project)]
    on = {m: pick_server(listed, m) for m in held} or {'': pick_server(listed, '')}
    return all(s.get('base_url') for s in on.values()) and all(
        readiness.selectable(on[m], m) for m in held
    )


def _scan_refusal(project) -> str:
    """Why no rulebook scan can run for this project at all ('' when one could): no AI is
    selected. A missing key, or a server model that has not passed Test server, is not this:
    the scan waits for one."""
    return (
        '' if _catalog_provider_for(_scan_agent_models(project).get('auditor') or '') else NO_MODEL
    )


def _scan_agent_models(project) -> dict:
    """The per-persona models a rulebook scan carries, the `auditor` slot filled
    whenever there is a model to fill it with: it is the model the scan runs on, so it is
    also what the scan's credential gate (`scan_claimable`) asks about. '' when the project
    has selected no AI.

    The UNPINNED auditor is resolved server-side, to the SCAN role for the harness's own
    provider — Sonnet on an Anthropic harness, the GPT scan model on a GPT harness, the
    review model itself on the project's own server (it has one model, no ladder). NOT the review
    model on a catalog vendor: that would quietly move an Anthropic quality-harness scan
    Sonnet→Opus, a spend change smuggled in as a routing fix."""
    harness_cfg = api._harness_config(project) or {}
    agent_models = dict(harness_cfg.get('agent_models') or {})
    if not agent_models.get('auditor'):
        review = harness_cfg.get('review_model') or ''
        provider = _catalog_provider_for(review)
        if provider == _ENDPOINT:
            agent_models['auditor'] = review
        else:
            agent_models['auditor'] = (
                _catalog_model_for('scan', [provider]) if provider else ''
            ) or ''
    return agent_models


def _current_effort(effort, model_id):
    """A stored effort, only while the CURRENT catalog still lists it for the slot's model:
    a catalog release that removes a level drops the effort at the source."""
    effort = effort or None
    if effort and effort not in _catalog_reasoning_levels(model_id):
        return None
    return effort


def _harness_config(project, override=None) -> dict | None:
    """The project's harness, resolved to a dict of models, efforts and switches. `override`
    (a DevToolsHarness) wins over the project FK. None when the project has selected no AI
    and connected no vendor a built-in serves (the gates then refuse with NO_MODEL).

    The row is re-pointed through the project's own provider
    (`harness_resolve.row_for_providers`), so the stored columns are a starting point and the
    catalog is authoritative. Resolution runs on a ROW dict carrying `id`. Efforts are
    validated against the RESOLVED models: a slot re-pointed onto a model with no reasoning
    ladder drops its effort."""
    providers = harness_resolve.connected_providers_for(project)
    # The project's own, else the workspace's default (`harness_resolve.workspace_default`),
    # else the vendor built-in below.
    from ..harness.resolve import harness_row

    h = override or project.harness
    base = harness_row(h) if h is not None else harness_resolve.workspace_default(project)
    if base is None:
        # No AI chosen is nothing selected, whatever keys are stored: every gate refuses with
        # NO_MODEL. Picking a vendor off the keys held is how it ran Claude (R577). A pin is a
        # choice: the pinned vendor's own built-in.
        pin = harness_resolve.VENDOR_HARNESS_FOR_PROVIDER.get(project.provider_pin or '')
        h = DevToolsHarness.objects.filter(pk=pin).first() if pin else None
        base = harness_row(h) if h is not None else None
    if base is None:
        return None
    row = harness_resolve.row_for_providers(
        base,
        providers,
        harness_resolve.server_model(project) if _ENDPOINT in providers else '',
    )
    return {
        'name': row['name'],
        'worker_model': row['worker_model'],
        'review_model': row['review_model'],
        # Per-slot reasoning effort.
        'worker_effort': _current_effort(row['worker_effort'], row['worker_model']),
        'review_effort': _current_effort(row['review_effort'], row['review_model']),
        'premap_enabled': row['premap_enabled'],
        'arch_review_enabled': row['arch_review_enabled'],
        'agent_models': row['agent_models'],
    }


def _clean_effort(model_id, effort, slot):
    """Normalize + validate a slot's reasoning effort against the CATALOG — the
    stored value must be one the model's runtime flag actually accepts, or the
    control is Potemkin again (FB-19). ''/None → None (unset). A value for a
    model with no reasoning_levels is refused, not stored-and-ignored."""
    effort = (effort or '').strip()
    if not effort:
        return None
    levels = _catalog_reasoning_levels(model_id)
    if effort not in levels:
        name = next((m['name'] for m in _CATALOG_SELECTABLE if m['id'] == model_id), model_id)
        detail = (
            f'{name} has no thinking levels'
            if not levels
            else f'{name} supports {", ".join(levels)} — not {effort!r}'
        )
        raise HttpError(400, f'Invalid {slot} effort: {detail}')
    return effort
