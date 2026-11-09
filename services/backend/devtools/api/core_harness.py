"""Harness resolution — tier, effort and provider re-pointing.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

from credentials_core.checks import readiness

# ── Harnesses (user-configurable model bundles) ────────────────────────────────
# Replaces the fixed intelligence_level tiers. Built-ins (fast/balanced/quality)
# are seeded by migration 0073 and read-only; customs belong to the request user.
# The runner receives the RESOLVED harness dict on the claim (see _harness_config).
# The only model ids a harness may reference. Loaded from the GENERATED catalog
# module (source of truth: services/model_catalog.json — Slice 3 of
# docs/private/QM_ADOPTION_PLAN.md); the old hand-maintained lockstep with the
# orchestrator's copy is now enforced by gen_model_catalog.py --check in tests.
# Same (id, label) tuple shape as before — API responses are byte-identical.
# Cloud-side provider resolution (parity §5.1). The rows live in the DB here; this
# module is only the tier/re-pointing logic, mirrored from the orchestrator and
# pinned against it by test_harness_resolution_2.py.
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


def _harness_models(cfg, *, ticket_roles=False) -> list:
    """Every model a resolved harness names: worker, review and each per-persona pin --
    with `ticket_roles`, only those a ticket run uses (the auditor pin is the scan's)."""
    agents = dict((cfg or {}).get('agent_models') or {})
    if ticket_roles:
        agents.pop('auditor', None)
    named = [(cfg or {}).get('worker_model'), (cfg or {}).get('review_model'), *agents.values()]
    return [m for m in named if m]


def _harness_providers(project, override=None) -> set:
    """Providers the RESOLVED harness actually needs — worker, review, and every
    per-persona pin, each read off its model's own row (`endpoint/<name>` is the project's
    server). An id no catalog row names adds nothing, and no harness at all is the empty
    set: nothing selected is never read as Claude.

    `override` mirrors _harness_config's: the gate must judge the harness the run
    will ACTUALLY use. A workflow-pinned session harness resolved AFTER the gate,
    so a GPT-only override on a project whose default harness was Claude passed a
    gate that never looked at a single GPT id — and died at runtime instead."""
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


def _ticket_refusal(project, override=None) -> str:
    """'' when a ticket run of this project has a model to run on, else the sentence. A model
    on the project's own server runs on pi (`runner/runtime/pi.py`); whether it passed Test
    server is the credential gate's question (`_endpoint_ready`), not this one."""
    cfg = api._harness_config(project, override=override)
    if not (cfg and cfg.get('worker_model')):
        return NO_MODEL
    return _server_split(project, cfg)


def _server_split(project, cfg) -> str:
    """The refusal for a run whose models are on two different servers (this computer's and
    the team's): a run reaches one server, so it is refused here, before it is dispatched --
    never left to the runner (`runner_endpoint.SPLIT`)."""
    from ..runner_endpoint import SPLIT
    from ..vendor_route import served

    held = [m for m in _harness_models(cfg) if _endpoint_held(m)]
    servers = {served(project, model=m).get('base_url') for m in held} - {None, ''}
    return SPLIT if len(servers) > 1 else ''


def _scan_refusal(project) -> str:
    """Why no rulebook scan can run for this project at all ('' when one could): no AI is
    selected. A missing key, or a server model that has not passed Test server, is not this:
    the scan waits for one."""
    return (
        '' if _catalog_provider_for(_scan_agent_models(project).get('auditor') or '') else NO_MODEL
    )


def _scan_agent_models(project) -> dict:
    """The per-persona models a rulebook scan claim carries, the `auditor` slot filled
    whenever there is a model to fill it with: it is the model the scan runs on, so it is
    also what the scan's credential gate (`scan_claimable`) asks about. '' when the project
    has selected no AI.

    The UNPINNED auditor is resolved server-side, to the SCAN role for the harness's own
    provider — Sonnet on an Anthropic harness, the GPT scan model on a GPT harness, the
    review model itself on the project's own server (it has one model, no ladder). Shipping
    the slot empty made the runner's SONNET fallback the real decision-maker. NOT the review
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
    """Claim-time re-check (FB-19): forward a stored effort only while the
    CURRENT catalog still lists it for the slot's model — a catalog release
    that removes a level must drop the effort at the source, not ship an
    invalid flag for the runner to silently degrade. Mirrors the orchestrator's
    harness._resolved; keep the two in step."""
    effort = effort or None
    if effort and effort not in _catalog_reasoning_levels(model_id):
        return None
    return effort


def _harness_config(project, override=None) -> dict | None:
    """Resolve the project's harness at claim time to the wire dict snapshotted on
    Run.harness_config and returned as NextJobOut.harness. `override` (a DevToolsHarness,
    e.g. RunSession.harness set by a workflow launch_run node) wins over the project
    FK — the same precedence shape as session.delivery_mode over project.delivery_mode.
    None when the project has selected no AI and connected no vendor a built-in serves (the
    gates then refuse with NO_MODEL; the runner refuses a harness-less claim too).

    PROVIDER RESOLUTION (2026-08-12) — this used to return the harness columns RAW,
    which is the gap migration 0086 documented: "Cloud `_harness_config` returns
    these columns RAW (no cloud-side re-resolution exists), so the placeholders WERE
    cloud behavior: codex/gemini projects were handed Claude ids at claim." 0086
    seeded each vendor row with its own vendor's explicit ids to stop the bleeding
    and named the cost — a catalog move now needs a data migration. The row is now
    re-pointed through the project's own provider (harness_resolve.row_for_providers,
    the same gate the desktop claim path uses), so the columns are a starting point
    rather than the answer, and the catalog is authoritative again.

    Resolution runs on a ROW dict carrying `id` — the wire dict below deliberately
    has none, and resolving THAT is a silent no-op (see harness_resolve's module
    docstring). The efforts are re-validated against the RESOLVED models, not the
    stored ones: re-pointing a slot onto Gemini, which has no reasoning ladder, must
    drop the effort rather than ship a flag the runner silently degrades."""
    providers = harness_resolve.connected_providers_for(project)
    # The project's own, else the workspace's default on this plane (on this computer: mine,
    # then the team's -- `harness_resolve.workspace_default`), else the vendor built-in below.
    from ..team_pass import harness_row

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
        # FB-19: per-slot reasoning effort. Additive keys in an existing dict —
        # old runners ignore them, no CONTRACT_VERSION bump.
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
