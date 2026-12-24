"""The model catalog every picker draws (`GET /models/`), and the check a stored model id passes.

`router` IS api.py's router, so the route registers on import. Every shared name is read as
`api.<name>` - one address per helper - so a test that patches it on `devtools.api` reaches
the real call site. The only model ids one may name come from the GENERATED catalog module
(source of truth: services/model_catalog.json; `gen_model_catalog.py --check` pins it), a
project's own server, or an id typed with its provider.
"""

from ninja import Query
from ninja.errors import HttpError

from credentials_core.checks import readiness
from llm_core import endpoint_rows

from .. import ai_model, api
from ..credresolve import key_sources, servers_for
from ..model_catalog_gen import ENDPOINT_PREFIX
from ..model_catalog_gen import NAMESPACES as _CATALOG_NAMESPACES
from ..model_catalog_gen import SELECTABLE as _CATALOG_SELECTABLE
from ..model_catalog_gen import reasoning_levels as _catalog_reasoning_levels
from ..model_catalog_gen import typed as _catalog_typed
from ..schemas import ModelCatalogEntryOut, ModelListOut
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


# Runtimes a model call can execute on: the CLI is picked per model and handed the matching
# credential; `endpoint` (a model on the project's own server) and a gateway's models (named by
# the gateway's own id) run on pi. Mirrored in frontend `components/runnableRuntimes.ts`,
# pinned equal by `apps/frontend/test/runnable_runtimes.test.mjs`.
RUNNABLE_RUNTIMES = frozenset({'claude', 'codex', 'pi', 'endpoint', *_CATALOG_NAMESPACES})
#: The longest typed model id, the picker's `MODEL_ID_MAX` (chat's `model` field holds 100).
TYPED_MAX = 100


def _assert_runnable(model_id):
    """Reject a model no run path can execute yet, with the reason. Unknown ids are not
    this function's business — `validate_model` rejects them."""
    row = next((m for m in _CATALOG_SELECTABLE if m['id'] == model_id), None)
    if row is not None and row['dialect'] not in RUNNABLE_RUNTIMES:
        raise HttpError(
            400,
            f"{row['name']} runs on {row['dialect']}, which can't run here yet — pick another model.",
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
        rest = name[len(ENDPOINT_PREFIX) :]
        return bool(rest.strip()) and len(name) <= ai_model.MODEL_MAX
    return name in _MODEL_IDS or (
        bool(_catalog_typed(name)) and len(name) <= TYPED_MAX and not any(c.isspace() for c in name)
    )


def validate_model(model_id: str) -> str:
    """The model id a project or workspace stores, stripped; '' clears it. 400 for an id no run
    path knows or can execute."""
    model_id = (model_id or '').strip()
    if model_id:
        _assert_runnable(model_id)
        if not _known(model_id):
            raise HttpError(400, f'Unknown model: {model_id}')
    return model_id


def _clean_effort(model_id, effort, slot):
    """Normalize + validate a reasoning effort against the CATALOG — the stored value must be
    one the model's runtime flag actually accepts. ''/None → None (unset). A value for a model
    with no reasoning_levels is refused, not stored-and-ignored."""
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


def _endpoint_models(request, project_id, workspace_id=None) -> list[ModelCatalogEntryOut]:
    """The rows for THIS project's own server — the per-project half of the catalog.

    Built from `llm_core.endpoint_rows.rows_from`, so every picker describes one connection
    one way. The connection is one encrypted blob on `ProjectCredential` (`models` /
    `embedding_models`, the probe's own keys — see `api/endpoint.py`); a project with no
    credential row is `{}`, no connection, no rows.

    OWNERSHIP GOES THROUGH `get_owned_project_or_404` AND ITS 404 IS SWALLOWED, on purpose.
    The model ids a box serves say what someone runs on their own GPUs, so a non-owner must
    not read them — and that helper is the one ownership read the rest of the endpoint
    routes already use (it filters `owner` + `deleted_at`, and raises 404 rather than 403 so
    a probe cannot enumerate other tenants' ids). But this route is not an endpoint route:
    it is the model picker, unconditionally 200 for any signed-in user today, and a project
    shared with a non-owner must keep getting the catalog rather than start 404ing the
    list the whole picker depends on. So the refusal degrades to "no server rows" — which
    cannot leak (a non-owner gets nothing) and breaks no existing caller.
    """
    # The servers whose models it may pick, in the order they are tried (its own, then its
    # workspace's: `credresolve.servers_for`). With no project, a workspace's own, for its
    # members.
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
    # Each server's own rows, its own statuses; the first server listing a model wins it.
    rows = []
    for stored, _ in servers:
        seen = {r.id for r in rows}
        rows += [r for r in _server_rows(stored) if r.id not in seen]
    return rows


def _server_rows(stored) -> list[ModelCatalogEntryOut]:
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
            thinking_ids=readiness.thinking(stored),
            windows=readiness.windows(stored),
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


@router.get('/models/', response=ModelListOut)
def list_models(
    request, project_id: int | None = Query(None), workspace_id: int | None = Query(None)
):
    """The models any picker may name, and the one it opens on (`model`: the project's, else
    its workspace's; with no project, the workspace's). With a `project_id` the rows that
    project's own server serves are appended; with only a `workspace_id` its members get the
    workspace's servers' rows. Neither is legal: the Create Project form gets the checked-in
    catalog and nothing else."""
    models = [_model_out(m) for m in _CATALOG_SELECTABLE] + _endpoint_models(
        request, project_id, workspace_id
    )
    project = _project_or_none(request, project_id)
    workspace = _workspace_or_none(request, workspace_id) if project is None else None
    chosen = ai_model.of(project, workspace) if project or workspace else ''
    return ModelListOut(
        models=models,
        chat_runtimes=api.chat_runtimes(project),
        chat_effort_runtimes=api.chat_effort_runtimes(project),
        agent_runtimes=api.agent_runtimes(),
        model=chosen,
        # What the stream route runs a send that names no model on; '' = nothing answers.
        chat_default_model=api.chat_default_model(project, workspace),
        ai_chosen=bool(chosen),
        key_sources=key_sources(project, workspace),
    )
