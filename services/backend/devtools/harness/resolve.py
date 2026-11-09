"""Cloud-side harness RESOLUTION — the layer migration 0086 recorded as missing.

0086's comment states the bug plainly: 0083 seeded placeholder Claude ids on the
theory that "every read path resolves per vendor", which was true on desktop
only. Cloud `_harness_config` returned the harness columns RAW, so the
placeholders WERE cloud behavior — codex/gemini projects were handed Claude ids
at claim. 0086 papered over it by seeding each vendor row with its own vendor's
explicit ids, and named the cost: "a catalog move now needs a data migration;
this migration is itself the proof."

This module is the missing half, so the columns stop being the answer. It is the
resolution logic of `services/orchestrator/harness.py` (`BUILTIN_TIERS`,
`_persona_tier`, `resolve_for_providers`, `_row_for_providers`) plus the provider
gate of `services/orchestrator/preview.py` (`connected_providers_for`), ported to
the cloud's inputs: the harness ROWS live in the DB here (backend is
authoritative — see CODEBASE_RULEBOOK "Backend is authoritative over the
orchestrator schema mirror"), and credentials come from `ProjectCredential`
rather than a desktop store.

The tier tables ARE duplicated across the two hosts, which is the drift hazard
0086 warned about. `test_harness_resolution_2.py::HarnessParityTest` pins them
byte-for-value against the orchestrator's copy, so the drift fails a test instead
of shipping as a wrong-vendor model id.

Two traps carried over from the orchestrator and worth restating, because both
are silent when broken:

1. Resolution keys off `harness['id']`. The wire dict `_harness_config` returns
   carries NO id, so resolving a wire dict is a silent no-op — resolution must
   run on the ROW.
2. The three cross-vendor built-ins are deliberately absent from `BUILTIN_TIERS`
   and `HARNESS_PROVIDER`. Single-provider re-pointing must pass them through
   untouched, or the foreign review slot collapses onto one vendor and the
   harness stops meaning what its name says.

Pure functions over duck-typed inputs; no queries, no I/O.
"""

from .. import model_catalog_gen as _catalog
from .. import providers
from ..credresolve import ANY_MODEL, PROJECT, resolved_keys
from ..vendor_route import served

# Personas whose model may be overridden per-harness. Mirrors api.AGENT_MODEL_PERSONAS.
AGENT_MODEL_PERSONAS = ('sherlock', 'bughunter', 'architect', 'auditor')

# harness id -> the vendor it IS. A vendor harness overrides connected-provider
# precedence: picking Gemini means Gemini on a project that also has Claude
# connected. The cross-vendor built-ins are deliberately NOT here — they have no
# single vendor, and re-pointing them would destroy the point of them.
HARNESS_PROVIDER = {p['builtin']: p['id'] for p in providers.REGISTRY if p['builtin']}
#: The vendor built-in a project PINNED to a provider runs when it picked no harness.
VENDOR_HARNESS_FOR_PROVIDER = {v: k for k, v in HARNESS_PROVIDER.items()}

# What each built-in asks for, as TIERS rather than model ids — one definition
# per shape, resolved against whatever the project connected. 'cheap'/'mid'/'best'
# name a slot in a vendor's own line-up, not a quality grade, which is what lets
# ONE definition serve every vendor. Retier 2026-08-10: writer is mid, reviewer
# is best. Must equal orchestrator/harness.py BUILTIN_TIERS (pinned by test).
BUILTIN_TIERS = {
    'claude': {'worker': 'mid', 'review': 'best'},
    'codex': {'worker': 'mid', 'review': 'best'},
    'gemini': {'worker': 'mid', 'review': 'best'},
    'quick_fix': {'worker': 'mid', 'review': 'mid'},
}


def _persona_tier(persona, tiers):
    """The tier a persona pin resolves at, per the harness's own shape: sherlock
    maps like the worker, architect like the review model. bughunter and auditor
    sit on 'mid' EXPLICITLY — riding the review tier was fine while review meant
    mid, but now that review is best it would move scan-shaped work onto the
    frontier slot."""
    if persona == 'sherlock':
        return tiers['worker']
    if persona == 'architect':
        return tiers['review']
    return 'mid'


def _stamp(harness: dict, tiers: dict, provider: str) -> dict:
    """Re-point every slot + persona pin of a built-in at one provider's line-up."""
    out = dict(harness)
    for slot, tier in tiers.items():
        picked = _catalog.model_for_tier(tier, provider)
        if picked:
            out[f'{slot}_model'] = picked
    agents = dict(out.get('agent_models') or {})
    for persona in AGENT_MODEL_PERSONAS:
        if not agents.get(persona):
            agents[persona] = _catalog.model_for_tier(_persona_tier(persona, tiers), provider)
    out['agent_models'] = agents
    return out


def resolve_for_providers(harness: dict, connected_providers=None) -> dict:
    """Re-point a built-in's models at the provider this project actually uses.

    The rule: codex means codex. A project holding only an OpenAI
    key must never be handed a claude-* id — not for the worker, not for the
    reviewer, not for the scan. When Anthropic IS connected the resolved ids are
    the ones that ship today, so nothing moves for existing projects.

    A CUSTOM harness is returned untouched: the user chose those models
    explicitly and this must not second-guess them.
    """
    tiers = BUILTIN_TIERS.get(harness.get('id'))
    if not tiers:
        return harness  # custom or cross-vendor — untouched
    # A VENDOR harness names its own vendor, and that beats whatever is connected.
    # Without this, a project with Claude AND Gemini connected that chose "Gemini"
    # would resolve to Claude via the precedence rule below.
    pinned = HARNESS_PROVIDER.get(harness.get('id'))
    if pinned:
        return _stamp(harness, tiers, pinned)
    providers = [p for p in (connected_providers or []) if p in set(_catalog.providers())]
    if not providers:
        return harness  # nothing connected — leave the defaults
    # ONE place decides precedence when several are connected. The provider is read
    # off the chosen model's OWN row (provider_for), never derived from its dialect:
    # a dialect is a CLI shape and vendors SHARE one — Gemini and a project's own
    # server both execute on pi, so a dialect scan is wrong-vendor by construction.
    provider = _catalog.provider_for(_catalog.default_model(providers)) or providers[0]
    return _stamp(harness, tiers, provider)


def server_model(project) -> str:
    """The model a tier built-in runs on for a project whose only AI is its own server: the
    first stored model that passed Test server, else the first stored one untested -- the
    credential gate then asks for Test server (D2: an untested model never runs) -- else ''."""
    from credentials_core.checks import readiness

    from ..credresolve import servers_for

    servers = [s for s, _ in servers_for(project)] if project is not None else []
    listed = [(s, str(n)) for s in servers for n in s.get('models') or []]
    ready = [n for s, n in listed if readiness.selectable(s, n)] or [n for _, n in listed]
    return f'{_catalog.ENDPOINT_PREFIX}{ready[0]}' if ready else ''


def _on_server(row: dict, model: str) -> dict:
    """Every slot and persona of a tier built-in on the server's one model (it has no ladder)."""
    return {**row, 'worker_model': model, 'review_model': model,
            'agent_models': {p: model for p in AGENT_MODEL_PERSONAS}}  # fmt: skip


def row_for_providers(row: dict, connected_providers=None, server: str = '') -> dict:
    """The claim path's provider gate: re-point a built-in ROW at its provider.

    The Anthropic-lead short-circuit is not an optimisation — it is what keeps the wire dict
    byte-identical for every existing Claude project, so this change moves
    nothing for them.
    """
    # A vendor harness decides its own provider, so the connected set gets no vote.
    if HARNESS_PROVIDER.get(row.get('id')):
        return resolve_for_providers(row, connected_providers)
    providers = [p for p in (connected_providers or []) if p in set(_catalog.providers())]
    if not providers:
        # A tier built-in follows the project's own server when that is all it connected
        # (`server`: `server_model`); never the seeded Claude ids. With no model named yet it
        # still sits on the server, so the gates ask for Test server, not for Anthropic.
        on_server = _catalog.ENDPOINT_PROVIDER in (connected_providers or [])
        if on_server and row.get('id') in BUILTIN_TIERS:
            return _on_server(row, server or _catalog.ENDPOINT_PREFIX)
        return row
    # UNPINNED rows (quick_fix) keep the Anthropic-lead guard: their tiers are
    # all-mid, so {} pins and stamped pins name the same models. PROVIDER, not
    # dialect — two vendors can share a CLI.
    if _catalog.provider_for(_catalog.default_model(providers)) == 'anthropic':
        return row
    return resolve_for_providers(row, providers)


def connected_providers_for(project) -> list:
    """Which providers model resolution may choose from, for THIS project.

    A PIN wins over credential presence, and is deliberately not filtered by
    whether that credential is currently set. Inferring the vendor from "which
    keys happen to be present" is what let a Codex project run Claude: any legacy
    Anthropic key outranks the Codex key via the catalog's provider preference.

    So a pinned project returns ONLY its pinned provider. If that credential is
    missing the list is still [pin], the resolved model is still that vendor's,
    and execution fails at the credential check — loudly, naming the missing
    thing. Falling back to the other vendor would silently spend a credential the
    owner did not choose, which is the exact hole this closes.

    Unpinned ('') infers from credentials, so existing projects are untouched
    until someone pins them. A server the project stored (`endpoint`) is a provider like any
    other: it is what the project holds to run on.
    """
    pin = (getattr(project, 'provider_pin', '') or '').strip() if project is not None else ''
    # An unknown pin is ignored rather than trusted — a typo must not route a run
    # to a vendor nobody configured. It falls through to inference below.
    if pin and pin in set(_catalog.providers()):
        return [pin]
    held = _inferred_providers(project)
    if project is not None and served(project, model=ANY_MODEL).get('base_url'):
        held.append(_catalog.ENDPOINT_PROVIDER)
    return held


def _inferred_providers(project) -> list:
    """Unpinned inference: the project's OWN keys when it spends its own and holds any; the
    workspace's only on workspace AI (`ai_source='workspace'`) or when it holds none. A key a
    member adds to the workspace never flips an OpenAI-only project to Claude. API keys and
    connections alike, off the one resolved map (`credresolve.resolved_keys`)."""
    if project is None:
        return []
    whose = {p: src for p, (k, src) in resolved_keys(project).items() if str(k or '').strip()}
    held = {p for p, src in whose.items() if src == PROJECT} or set(whose)
    return [p for p in _catalog.providers() if p in held]


# ── The workspace's default on THIS plane ─────────────────────────────────────
# Work with no harness of its own (a project's, a run's) runs on the workspace's default. On this
# computer that is, first, MY harness for the hosted workspace the work is for (just me, kept
# here, never sent), while it can run; else the team's default the pass carries; else the
# workspace's own row. Hosted: the workspace's own row. ONE place every caller reads it from.


def _slots(row: dict) -> list:
    return [
        m
        for m in (
            row.get('worker_model'),
            row.get('review_model'),
            *(row.get('agent_models') or {}).values(),
        )
        if m
    ]


def runnable(row: dict, project=None, workspace=None) -> bool:
    """Whether every model `row` names can run here now: its vendor held (a key, a sign-in, the
    team's), and a model on a server passed Test server on the server that serves it."""
    from credentials_core.checks import readiness

    from ..credresolve import held_providers, server_for

    slots = _slots(row)
    held = held_providers(project, workspace=workspace)
    for model in slots:
        provider = _catalog.provider_for(model)
        if provider not in held:
            return False
        if provider == _catalog.ENDPOINT_PROVIDER and not readiness.selectable(
            server_for(project, workspace=workspace, model=model), model
        ):
            return False
    return bool(slots)


def mine(workspace, project=None) -> dict:
    """MY harness for the hosted workspace the work is for, on this computer; {} for none (and
    always on hosted)."""
    from .. import this_computer
    from ..models import WorkspaceCredential
    from ..team_pass import harness_row

    if workspace is None or not this_computer._desktop():
        return {}
    tag = (
        getattr(project, 'cloud_workspace_id', None) if project is not None else this_computer.tag()
    )
    row = (
        WorkspaceCredential.objects.filter(workspace=workspace, cloud_workspace_id=tag)
        .select_related('harness')
        .first()
    )
    return harness_row(row.harness) if row is not None and row.harness_id else {}


def workspace_default(project=None, workspace=None) -> dict | None:
    """The harness row work with none of its own runs on here (see above), or None."""
    from ..credresolve.team import team_harness
    from ..team_pass import harness_row

    workspace = workspace if workspace is not None else getattr(project, 'workspace', None)
    own = mine(workspace, project)
    if own and runnable(own, project, workspace):
        return own
    team = team_harness(project)
    if team:
        return team
    if workspace is not None and workspace.harness_id:
        return harness_row(workspace.harness)
    # Mine cannot run and nothing else is chosen: still mine, so the refusal names its models.
    return own or None
