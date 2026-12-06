"""Harnesses — user-configurable model bundles.

Lifted verbatim out of `api.py`. `router` IS api.py's router, so these routes
register on import; api.py imports the split modules last, and that import order
is the route-registration order. Every shared name is read as `api.<name>` - one
address per helper, and never a by-value import, so a test that patches it on
`devtools.api` reaches the real call site.
"""

import re
import uuid

from ninja import Query
from ninja.errors import HttpError

from credentials_core.checks import readiness
from llm_core import endpoint_rows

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
from ..credresolve import TEAM, key_sources, servers_for, team_workspace
from ..harness import resolve as harness_resolve
from ..harness import scope
from ..model_catalog_gen import ENDPOINT_PREFIX
from ..model_catalog_gen import NAMESPACES as _CATALOG_NAMESPACES
from ..model_catalog_gen import SELECTABLE as _CATALOG_SELECTABLE
from ..model_catalog_gen import reasoning_levels as _catalog_reasoning_levels
from ..model_catalog_gen import typed as _catalog_typed
from ..models import DevToolsHarness
from ..schemas import HarnessCreate, HarnessListOut, HarnessOut, HarnessUpdate, ModelCatalogEntryOut
from .members import _workspace_member_or_403

router = api.router


MODEL_CATALOG = [(m['id'], m['name']) for m in _CATALOG_SELECTABLE]


def _model_out(row):
    """Catalog row -> API shape for the model picker."""
    return ModelCatalogEntryOut(
        id=row['id'],
        name=row['name'],
        provider=row['provider'],
        runtime=row['dialect'],
        capabilities=list(row.get('capabilities') or []),
        aliases=list(row.get('aliases') or []),
        tier=row.get('tier') or '',
        reasoning_levels=list(row.get('reasoning_levels') or []),
        context_window=row.get('context_window') or 0,
        default_reasoning_level=row.get('default_reasoning_level') or '',
    )


_MODEL_IDS = {m for m, _ in MODEL_CATALOG}


AGENT_MODEL_PERSONAS = harness_resolve.AGENT_MODEL_PERSONAS


def _harness_out(h) -> HarnessOut:
    return HarnessOut(
        id=h.id,
        name=h.name,
        description=h.description,
        is_builtin=h.is_builtin,
        worker_model=h.worker_model,
        review_model=h.review_model,
        worker_effort=h.worker_effort or None,
        review_effort=h.review_effort or None,
        premap_enabled=h.premap_enabled,
        arch_review_enabled=h.arch_review_enabled,
        agent_models=h.agent_models or {},
        provider=HARNESS_PROVIDER.get(h.id, ''),
        listed=(not h.is_builtin) or h.id in LISTED_BUILTIN_IDS,
        team=h.workspace_id is not None,
    )


#: A built-in's own sentence naming the models it runs ("Sonnet writes, Sonnet reviews.").
_WRITES_REVIEWS = re.compile(r'^\S+ writes, \S+ reviews\.')


def _as_run_on(project, h, names) -> HarnessOut:
    """A built-in as it runs on THIS project: its slots re-pointed the way the claim does
    (`_harness_config`), and its "<x> writes, <y> reviews." sentence said from those models,
    so Quick Fix on a project's own server does not read "Sonnet writes"."""
    out = _harness_out(h)
    if project is None or not h.is_builtin:
        return out
    cfg = api._harness_config(project, override=h)
    worker, review = cfg['worker_model'], cfg['review_model']
    if (worker, review) == (h.worker_model, h.review_model):
        return out
    # A server with no model listed yet runs on the bare prefix: say whose it is, not ''.
    name = lambda m: names.get(m) or m.removeprefix(ENDPOINT_PREFIX) or 'Your server'  # noqa: E731
    return out.model_copy(
        update={
            'worker_model': worker,
            'review_model': review,
            'worker_effort': cfg['worker_effort'],
            'review_effort': cfg['review_effort'],
            'agent_models': cfg['agent_models'],
            'description': _WRITES_REVIEWS.sub(
                f'{name(worker)} writes, {name(review)} reviews.', h.description
            ),
        }
    )


def _listing_order(h):
    """Built-ins first, the single-vendor AIs before the mixed crews, each by name -- no
    vendor is first by choice -- then the user's own in the order they made them."""
    if not h.is_builtin:
        return (1, 0, '', h.created_at)
    return (0, h.id not in HARNESS_PROVIDER, h.name.lower(), h.created_at)


# The built-ins a human picks between, mirroring orchestrator/harness.py
# (HARNESS_PROVIDER / LISTED_BUILTIN_IDS — keep the two in step). Vendor rows
# are seeded by 0083 (retiered by 0086), cross-vendor rows by 0086.
# HARNESS_PROVIDER says which single vendor a harness IS; the cross-vendor
# builtins are deliberately NOT in it (they have no single vendor, and desktop
# resolution must pass them through untouched), which is why LISTED_BUILTIN_IDS
# is an explicit tuple rather than derived from it — listing and provider
# pinning are separate facts.
# Re-exported, not redefined: resolution keys off this map, so a second copy here
# would be a wrong-vendor bug waiting for someone to edit one of them.
HARNESS_PROVIDER = harness_resolve.HARNESS_PROVIDER


LISTED_BUILTIN_IDS = (
    'claude',
    'codex',
    'gemini',
    'claude_codex',
    'claude_gemini',
    'claude_codex_gemini',
)


# Runtimes a ticket run can actually execute: the runner routes every ticket-lifecycle model
# call through run_model dispatch (runner/main.py), which picks the CLI per model and delivers
# the matching credential -- `endpoint` (a model on the project's own server) on pi since
# 2026-10-19 -- and a gateway's models (named here by the gateway's own id, as every served
# roster names one) on pi too. Mirrored in frontend `components/runnableRuntimes.ts`
# (TICKET_RUN_RUNTIMES), pinned equal by `apps/frontend/test/runnable_runtimes.test.mjs`.
RUNNABLE_RUNTIMES = frozenset({'claude', 'codex', 'pi', 'endpoint', *_CATALOG_NAMESPACES})
#: The longest typed model id, the picker's `MODEL_ID_MAX` (chat's `model` field holds 100).
TYPED_MAX = 100


def _assert_runnable(model_id):
    """Reject a model no run path can execute yet, with the reason. Unknown ids are not
    this function's business — `_validate_harness_models` rejects them."""
    row = next((m for m in _CATALOG_SELECTABLE if m['id'] == model_id), None)
    if row is not None and row['dialect'] not in RUNNABLE_RUNTIMES:
        raise HttpError(
            400,
            (
                f"{row['name']} runs on {row['dialect']}, which ticket runs can't "
                f'execute yet — pick another model for this slot.'
            ),
        )


def _known(model_id) -> bool:
    """A catalog id, a model on a project's own server (`endpoint/<name>`, the id its picker
    rows carry; which server is the project's, and whether that model passed Test server there,
    read when it runs), or an id stored with its provider -- a vendor's, typed in the picker
    ("Use a model ID…"), `<provider>/<id>`, or a gateway's (`openrouter/<vendor>/<model>`): one
    word of a sensible length, whose wrong spelling fails when it runs, with the provider's
    error. A bare id no catalog holds names no vendor and is refused."""
    name = model_id or ''
    if name.startswith(ENDPOINT_PREFIX):
        return bool(name[len(ENDPOINT_PREFIX) :].strip())
    return name in _MODEL_IDS or (
        bool(_catalog_typed(name)) and len(name) <= TYPED_MAX and not any(c.isspace() for c in name)
    )


def _validate_harness_models(worker_model, review_model, agent_models):
    """Every model id must be one we know AND be executable by a runtime the runner routes
    to or held for the project's own server; agent_models keys must be known personas.
    None worker/review means "field not being updated" (PUT partial)."""
    for model_id in (worker_model, review_model):
        if model_id is not None:
            _assert_runnable(model_id)
            if not _known(model_id):
                raise HttpError(400, f'Unknown model: {model_id}')
    for persona, model_id in (agent_models or {}).items():
        if persona not in AGENT_MODEL_PERSONAS:
            raise HttpError(400, f'Unknown agent: {persona}')
        _assert_runnable(model_id)
        if not _known(model_id):
            raise HttpError(400, f'Unknown model: {model_id}')


def _endpoint_models(request, project_id, workspace_id=None) -> list[ModelCatalogEntryOut]:
    """The rows for THIS project's own server — the per-project half of the catalog.

    THE CLOUD HALF OF `harness_endpoint.rows`, built from the same
    `llm_core.endpoint_rows.rows_from` the desktop calls, so the two pickers cannot
    describe one connection two ways. Only the READ of the stored shape differs: the
    orchestrator keeps the connection on the project row, the cloud keeps it as one
    encrypted blob on `ProjectCredential` under its own spelling (`models` /
    `embedding_models`, the probe's own keys — see `api/endpoint.py`). A project with no
    credential row at all is `{}`, which is a project with no connection, which is no rows.

    OWNERSHIP GOES THROUGH `get_owned_project_or_404` AND ITS 404 IS SWALLOWED, on purpose.
    The model ids a box serves say what someone runs on their own GPUs, so a non-owner must
    not read them — and that helper is the one ownership read the rest of the endpoint
    routes already use (it filters `owner` + `deleted_at`, and raises 404 rather than 403 so
    a probe cannot enumerate other tenants' ids). But this route is not an endpoint route:
    it is the model picker, unconditionally 200 for any signed-in user today, and a project
    shared with a non-owner must keep getting the built-ins rather than start 404ing the
    list the whole picker depends on. So the refusal degrades to "no server rows" — which
    cannot leak (a non-owner gets nothing) and breaks no existing caller.
    """
    # The servers whose models it may pick, in the order they are tried (its own, its
    # workspace's, the team's: `credresolve.servers_for`) -- a model only the team's serves
    # runs there. With no project, a workspace's own (its AI Chat and agents), for its members.
    try:
        if project_id is not None:
            servers = servers_for(api.get_owned_project_or_404(request, project_id))
        elif workspace_id is not None:
            servers = servers_for(
                None, workspace=_workspace_member_or_403(request, workspace_id).workspace
            )
        else:
            return []
    except HttpError:
        return []
    # Each server's own rows, its own statuses: a model both list is a row under each (the
    # team's tagged), so one that passed on the team's only is pickable there.
    rows = []
    for stored, whose in servers:
        seen = {(r.id, r.source) for r in rows}
        rows += [
            r
            for r in _server_rows(stored, 'team' if whose == TEAM else '')
            if (r.id, r.source) not in seen
        ]
    return rows


def _server_rows(stored, source='') -> list[ModelCatalogEntryOut]:
    """One server's rows, its untested models blocked (D2)."""
    # FAIL CLOSED ON A SHAPE, not just on a failed decrypt. `ProjectCredential.endpoint`
    # guarantees `{}` when the blob cannot be decrypted or parsed, and it does that
    # deliberately because a raise on this path takes a whole screen down (R127). But a
    # blob that decrypts to well-formed JSON of the WRONG SHAPE — a list, a string, a
    # bare number — passes straight through it, and `.get` on that is an AttributeError,
    # i.e. a 500 on the only route the model picker reads. The setter can't write one,
    # so this is defence rather than a live path; it costs one line to keep the posture
    # that property argues for instead of undoing it here.
    if not isinstance(stored, dict):
        return []
    # The row keys ARE this schema's fields, asserted in llm_core's own suite — so the
    # shared builder stays the one definition of the shape instead of a dict this module
    # re-spells on the way past.
    return [
        ModelCatalogEntryOut(**row)
        for row in endpoint_rows.rows_from(
            stored.get('models'),
            stored.get('embedding_models'),
            readiness.blocked(stored, stored.get('models')),
            source,
            readiness.thinking(stored),
            readiness.windows(stored),
        )
    ]


def _project_or_none(request, project_id):
    """The project the picker is open on, None before one exists or for one this user may
    not open -- the list itself stays a 200 either way (see `_endpoint_models`)."""
    if project_id is None:
        return None
    try:
        return api.get_project_or_404(request, project_id)
    except HttpError:
        return None


def _workspace_or_none(request, workspace_id):
    """With no project, the workspace whose AI Chat the picker is open on -- None for one this
    user is not a member of, and the list stays a 200 (`_project_or_none`)."""
    if workspace_id is None:
        return None
    try:
        return _workspace_member_or_403(request, workspace_id).workspace
    except HttpError:
        return None


@router.get('/harnesses/', response=HarnessListOut)
def list_harnesses(
    request, project_id: int | None = Query(None), workspace_id: int | None = Query(None)
):
    """The built-ins, the user's own harnesses, and the models any of them may name; with a
    `workspace_id` they are a member of, that workspace's TEAM harnesses too (`harness/scope`).

    `project_id` is OPTIONAL and additive: with one in scope the rows that project's own
    server serves are appended. The SPA has always sent it here (`projectsApi.listHarnesses`)
    and this plane ignored it; null is legal and means "before any project exists" — the
    Create Project form, which gets the checked-in catalog and nothing else.

    A QUERY PARAM RATHER THAN A SECOND PATH, deliberately: `api_parity_declared.py` is a
    shrink-only ratchet and a new one-sided path would need a row in it, while the shared
    frontend already calls this one path on both planes.
    """
    qs = scope.listed(request.user, workspace_id)
    models = [_model_out(m) for m in _CATALOG_SELECTABLE] + _endpoint_models(
        request, project_id, workspace_id
    )
    names = {m.id: m.name for m in models}
    project = _project_or_none(request, project_id)
    workspace = _workspace_or_none(request, workspace_id) if project is None else None
    return HarnessListOut(
        harnesses=[_as_run_on(project, h, names) for h in sorted(qs, key=_listing_order)],
        models=models,
        chat_runtimes=api.chat_runtimes(project),
        chat_effort_runtimes=api.chat_effort_runtimes(project),
        agent_runtimes=api.agent_runtimes(),
        # What the stream route runs a send that names no model on; '' = nothing answers.
        chat_default_model=api.chat_default_model(project, workspace),
        ai_chosen=(
            api._harness_config(project) is not None
            if project is not None
            else harness_resolve.workspace_default(None, workspace) is not None
        ),
        key_sources=key_sources(project, workspace),
        team_workspace=team_workspace(),
    )


@router.post('/harnesses/', response=HarnessOut)
def create_harness(request, data: HarnessCreate):
    name = (data.name or '').strip()
    if not name:
        raise HttpError(400, 'Harness name is required')
    if len(name) > 100:
        raise HttpError(400, 'Harness name too long (max 100 characters)')
    if len(data.description or '') > 500:
        raise HttpError(400, 'Description too long (max 500 characters)')
    _validate_harness_models(data.worker_model, data.review_model, data.agent_models)
    # A team harness is its workspace's, no one person's: a member leaving never deletes it.
    team = None if data.workspace_id is None else scope.team_home(request.user, data.workspace_id)
    h = DevToolsHarness.objects.create(
        id=uuid.uuid4().hex,
        name=name,
        description=data.description,
        owner=None if team else request.user,
        workspace_id=team,
        is_builtin=False,
        worker_model=data.worker_model,
        review_model=data.review_model,
        worker_effort=api._clean_effort(data.worker_model, data.worker_effort, 'worker'),
        review_effort=api._clean_effort(data.review_model, data.review_effort, 'review'),
        premap_enabled=data.premap_enabled,
        arch_review_enabled=data.arch_review_enabled,
        agent_models=data.agent_models,
    )
    return _harness_out(h)


@router.put('/harnesses/{harness_id}/', response=HarnessOut)
def update_harness(
    request, harness_id: str, data: HarnessUpdate, workspace_id: int | None = Query(None)
):
    h = scope.changeable(request.user, harness_id, workspace_id)
    if h.is_builtin:
        raise HttpError(400, 'Built-in harnesses are read-only')
    if data.name is not None and not data.name.strip():
        raise HttpError(400, 'Harness name is required')
    if data.name is not None and len(data.name.strip()) > 100:
        raise HttpError(400, 'Harness name too long (max 100 characters)')
    if data.description is not None and len(data.description) > 500:
        raise HttpError(400, 'Description too long (max 500 characters)')
    for field in (
        'name',
        'description',
        'worker_model',
        'review_model',
        'premap_enabled',
        'arch_review_enabled',
        'agent_models',
    ):
        value = getattr(data, field)
        if value is not None:
            setattr(h, field, value.strip() if field == 'name' else value)
    _validate_harness_models(h.worker_model, h.review_model, h.agent_models)
    # Efforts AFTER the models land, so a same-PUT model change is what the
    # effort is validated against. '' clears; None leaves the stored value —
    # unless the slot's model changed and the stored effort no longer fits it,
    # in which case keeping it would re-create the exact lie this fixes.
    for slot, model_field, effort_field in (
        ('worker', 'worker_model', 'worker_effort'),
        ('review', 'review_model', 'review_effort'),
    ):
        sent = getattr(data, effort_field)
        if sent is not None:
            setattr(h, effort_field, api._clean_effort(getattr(h, model_field), sent, slot))
        elif getattr(h, effort_field) and getattr(h, effort_field) not in _catalog_reasoning_levels(
            getattr(h, model_field)
        ):
            setattr(h, effort_field, None)
    h.save()
    return _harness_out(h)


@router.delete('/harnesses/{harness_id}/', response=dict)
def delete_harness(request, harness_id: str, workspace_id: int | None = Query(None)):
    h = scope.changeable(request.user, harness_id, workspace_id)
    if h.is_builtin:
        raise HttpError(400, 'Built-in harnesses are read-only')
    scope.refuse_default(h)
    # PROTECT would raise anyway — surface it as a clean 409 with the count instead.
    assigned = h.projects.count()
    if assigned:
        raise HttpError(409, f'Harness is assigned to {assigned} project(s)')
    h.delete()
    return {'ok': True}
