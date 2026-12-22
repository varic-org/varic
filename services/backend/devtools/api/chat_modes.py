"""Which model a chat turn runs on, and whether it may run here.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

from ninja.errors import HttpError

# ── Harnesses (user-configurable model bundles) ────────────────────────────────
# Replaces the fixed intelligence_level tiers. Built-ins (fast/balanced/quality)
# are seeded by migration 0073 and read-only; customs belong to the request user.
# The runner receives the RESOLVED harness dict on the claim (see _harness_config).
# The only model ids a harness may reference. Loaded from the GENERATED catalog
# module (source of truth: services/model_catalog.json — Slice 3);
# the old hand-maintained lockstep with the
# orchestrator's copy is now enforced by gen_model_catalog.py --check in tests.
# Same (id, label) tuple shape as before — API responses are byte-identical.
# Cloud-side provider resolution (parity §5.1). The rows live in the DB here; this
# module is only the tier/re-pointing logic, mirrored from the orchestrator and
# pinned against it by test_harness_resolution_2.py.
from credentials_core.checks import readiness
from llm_core import endpoint_rows

from .. import api, providers
from ..model_catalog_gen import ENDPOINT_PREFIX as _ENDPOINT_PREFIX
from ..model_catalog_gen import ENDPOINT_PROVIDER as _ENDPOINT_PROVIDER
from ..model_catalog_gen import NAMESPACES as _CATALOG_NAMESPACES
from ..model_catalog_gen import SELECTABLE as _CATALOG_SELECTABLE
from ..model_catalog_gen import dialect_for as _catalog_dialect_for
from ..model_catalog_gen import model_for as _catalog_model_for
from ..model_catalog_gen import model_for_tier as _catalog_model_for_tier
from ..model_catalog_gen import provider_for as _catalog_provider_for
from ..model_catalog_gen import providers as _catalog_providers
from ..provider_gate import anthropic_only_refusal, pin_for
from .core_harness import NO_MODEL

# The dialects the ANTHROPIC path can execute — the in-process SDK client, which
# speaks one dialect and always will. Named, not inlined, because the roster is the
# thing that moves when a runtime is added: the orchestrator's twin
# (`workflow_models.py`) spent a release a dialect behind precisely because its roster
# was a literal nobody had to revisit.
#
# It is NO LONGER the whole answer for cloud chat. The streamed turn grew a second
# execution seam — `chat_vendor_rounds.run_rounds`, the owned tool loop over
# `vendor_tools.tool_round` — and a turn that seam serves arrives here with `vendor`
# set and is admitted whatever its dialect. This set is what is left: what can run when
# no vendor loop serves the turn.
_RUNNABLE_DIALECTS = frozenset({'claude'})

#: A send that names no model on a project with no AI chosen, whatever keys it holds (R577).
NO_CHAT_MODEL = NO_MODEL


def _resolve_chat_model(model_id, project=None) -> str:
    """The model a chat turn actually runs on. '' means "server, you decide".

    The frontend sends `model: ''` for "use the project default", and the answer is
    `chat_default_model` -- the function `GET /harnesses/` serves the picker from, so the
    name on the row and the model that answers cannot differ.

    A chosen AI that cannot answer still has to be REFUSED in its own words, and the gates
    downstream do that against a model: the cheap tier of the vendor its AI runs on (so a
    Claude project with no key is told Claude is not connected) -- or, on a gateway, which
    has no tiers, the model its AI names there. A project that chose no AI is refused here,
    whatever keys it holds: a saved key is not a choice (R577).

    A NAMED model is returned untouched — including an id in no catalog, which may
    be a BYO id. Chat is not the place to start rejecting values that used to work
    (same position `run_builder._resolve_agent_model` takes)."""
    model_id = (model_id or '').strip()
    if model_id:
        return model_id
    chosen = chat_default_model(project)
    if not chosen and project is not None:
        chosen = _catalog_model_for('classifier', sorted(api._harness_providers(project)))
        gateway = (m for m in _chosen_models(project) if _runtime_of(m) in _CATALOG_NAMESPACES)
        chosen = chosen or next(gateway, '')
    if not chosen:
        raise HttpError(400, NO_CHAT_MODEL)
    return chosen


def no_ai(*, held=False, elsewhere=None) -> str:
    """The refusal for a workspace chat (no project) that names no model and has no default,
    naming no vendor: nothing connected, or (`held`) something connected but no AI chosen for
    the workspace -- a saved key is not a choice (R577). `elsewhere`: (project name, provider)
    when the workspace holds nothing but a project in it does -- an AI connected while creating
    that project and kept on it (R616) -- named by the registry's label, never a vendor."""
    if held:
        return (
            'No AI chosen for this workspace — pick a model in the chat, or choose the '
            "workspace's AI in Workspace settings → Harness."
        )
    if elsewhere:
        name, provider = elsewhere
        return (
            f'{providers.label(provider)} is connected to project {name} only. Connect it '
            'for the workspace in Workspace settings → AI providers.'
        )
    return (
        'No AI provider is connected to this workspace yet — connect one in '
        'Workspace settings → AI providers.'
    )


def _answers(project, model_id, workspace=None) -> bool:
    """Whether a chat turn on `model_id` would be answered here now: every refusal
    `chat_stream` can give for the model and its credential, asked in its order. With no
    project, the workspace's chat (`chat_workspace`)."""
    from .. import chat_vendor_rounds, chat_workspace, subscription_llm

    try:
        vendor = chat_vendor_rounds.vendor_provider(project, model_id)
        _assert_chat_model(model_id, project, vendor)
        if vendor:
            chat_vendor_rounds.vendor_chat_model(model_id, vendor)
            chat_vendor_rounds.vendor_target(project, vendor, model_id, workspace=workspace)
        elif project is None:
            if not chat_workspace.holds_subscription(workspace, model_id):
                chat_workspace.claude_key(workspace)
        elif subscription_llm.serves(project, model_id):
            return subscription_llm.available(project, model_id)
        else:
            api._resolve_anthropic_key(project)
    except HttpError:
        return False
    return True


def _default_order(project, workspace=None) -> list:
    """The vendors a default may come from, first choice first: the pin, else the chosen AI --
    the project's harness's vendors, the writer's first (`_harness_providers`' harness); with
    no project, the workspace's default harness.

    Nothing else. A key saved for another vendor adds rows to the picker and never moves the
    default; a chosen AI that cannot answer is refused in its own words rather than moved onto
    a vendor nobody chose; no AI chosen is no default at all (R577)."""
    pin = pin_for(project)
    if pin in _catalog_providers():
        return [pin]
    chosen = map(_catalog_provider_for, _chosen_models(project, workspace))
    return list(dict.fromkeys(p for p in chosen if p))


def _chosen_models(project, workspace=None) -> list:
    """The models the chosen AI names, the writer's first: the project's harness; with no
    project, the workspace's default harness."""
    if project is not None:
        cfg = api._harness_config(project) or {}
    else:
        # The workspace's default on this plane: on this computer mine, then the team's.
        from ..harness import resolve as harness_resolve

        cfg = harness_resolve.workspace_default(None, workspace) or {}
    slots = [cfg.get('worker_model'), cfg.get('review_model')]
    slots += (cfg.get('agent_models') or {}).values()
    return [m for m in slots if m]


def _default_candidates(project, provider, workspace=None) -> list:
    """The models a default on `provider` may be: its cheap tier. A vendor with no tiers has
    none to stand in: the server connected offers each model it serves that can hold a chat,
    and any other (a gateway) the models the chosen AI itself names on it."""
    if provider != _ENDPOINT_PROVIDER:
        cheap = _catalog_model_for_tier('cheap', provider)
        return [cheap] if cheap else [
            m for m in _chosen_models(project, workspace) if _catalog_provider_for(m) == provider
        ]  # fmt: skip
    from ..credresolve import servers_for

    # Every server the work may pick from: this one's own, then its workspace's (`servers_for`).
    rows = [
        row
        for stored, _ in servers_for(project, workspace=workspace)
        for row in endpoint_rows.rows_from(
            stored.get('models'),
            stored.get('embedding_models'),
            readiness.blocked(stored, stored.get('models')),
        )
    ]
    return [
        r['id']
        for r in rows
        if not {endpoint_rows.EMBEDDING, endpoint_rows.UNTESTED} & set(r['capabilities'])
    ]


def chat_default_model(project=None, workspace=None) -> str:
    """The model a send that names none runs on -- the picker's default row, served on
    `GET /harnesses/` -- or '' when nothing connected can answer. With no project, the
    workspace's AI Chat on the workspace's own accounts; with neither, ''.

    A default is only ever a model that answers (`_answers`): a project whose one
    connection was its own server was offered "Project default · Haiku 4.5" and refused."""
    if project is None and workspace is None:
        return ''
    for provider in _default_order(project, workspace):
        for model_id in _default_candidates(project, provider, workspace):
            if _answers(project, model_id, workspace):
                return model_id
    return ''


def _assert_chat_model(model_id, project=None, vendor=''):
    """Cloud mirror of orchestrator chat.assert_chat_model: may THIS turn run here?

    `vendor` is the provider the CALLER has already resolved to serve this turn on the
    owned vendor loop (`chat_vendor_rounds.vendor_provider`), or '' when nothing does.
    A parameter, not a lookup, so the caller's election is visible at the call site: the
    stream route drives the loop, so it can run a GPT or Gemini row and passes the provider
    that will run it; '' keeps every refusal below.

    WHY A SERVED TURN IS ADMITTED WHOLE — pin gate included. Both refusals below say
    the same thing in two ways: *this host would have to spend Anthropic to answer
    you*. That was true of every cloud chat turn until the loop landed; it is not true
    of a turn the loop serves, which spends the project's own key for the vendor the
    model belongs to. The pin gate is a CREDENTIAL guard ("codex means codex ... if it
    is using other key for doing anything, that means it's a security hole"), and a
    served turn honours it rather than evades it. The missing credential for THAT
    vendor is its own loud 400, next door in `vendor_api_key`.

    Unserved, nothing moves: the pin gate first (a project pinned elsewhere must not
    chat on the Anthropic client at all), then the roster — a codex/pi model
    refused BY NAME at the door, because otherwise the conversation row is written and
    the user gets a raw upstream model_not_found in an SSE error frame
    (MODEL_PICKER_SPEC.md §5)."""
    if vendor:
        return
    refusal = anthropic_only_refusal(project, 'cloud chat')
    if refusal:
        raise HttpError(400, refusal)
    row = next((m for m in _CATALOG_SELECTABLE if m['id'] == model_id), None)
    if row is not None and row['dialect'] not in _RUNNABLE_DIALECTS:
        raise HttpError(
            400,
            (
                f"{row['name']} can't run in chat yet — chat is on Claude, and "
                f'{row["name"]} runs on {row["dialect"]}. It is available for ticket '
                f'runs. Pick a Claude model to chat.'
            ),
        )


def chat_runtimes(project=None) -> list[str]:
    """The catalog `runtime` values a streamed chat turn runs for `project` on this server:
    what the chat picker may offer (`GET /harnesses/` serves it as `chat_runtimes`).

    Read off the gate itself -- a runtime is in when `_assert_chat_model` admits a model of
    it, asked exactly as `chat_stream` asks -- so the picker and the route cannot disagree.
    The roster used to be a second list in the frontend, and a local project was offered
    ChatGPT, Gemini and its own server while this server refused all three."""
    from .. import chat_vendor_rounds

    def admitted(model_id):
        try:
            _assert_chat_model(
                model_id, project, chat_vendor_rounds.vendor_provider(project, model_id)
            )
        except HttpError:
            return False
        return True

    return sorted({_runtime_of(i) for i in _roster_ids() if admitted(i)})


def agent_runtimes() -> list[str]:
    """The catalog `runtime` values a workflow agent step runs on this server: what the step's
    picker may offer (`GET /harnesses/` serves it as `agent_runtimes`). Read off the step's own
    every vendor's models and every gateway's."""
    return sorted({_runtime_of(i) for i in _roster_ids()})


def _roster_ids() -> list:
    """One id per kind of model a picker can hold: every selectable row, the bare namespace
    for a server the project connected, and one well-formed id per gateway namespace."""
    return (
        [m['id'] for m in _CATALOG_SELECTABLE]
        + [_ENDPOINT_PREFIX]
        + [f'{ns}/vendor/model' for ns in _CATALOG_NAMESPACES]
    )


def _runtime_of(model_id) -> str:
    """The roster's word for `model_id`: its catalog runtime -- or, for a gateway's id, the
    gateway. Its runtime (`pi`) is one a catalog vendor shares, and whether chat serves the
    gateway is its own answer (its own key, its own switch)."""
    provider = _catalog_provider_for(model_id)
    return provider if provider in _CATALOG_NAMESPACES else _catalog_dialect_for(model_id)


def chat_effort_runtimes(project=None) -> list[str]:
    """The `chat_runtimes` whose turn APPLIES the effort a send carries (`GET /harnesses/`
    serves it as `chat_effort_runtimes`); the picker draws a reasoning dial only for these.

    A turn the vendor loop serves applies it where that vendor's tool round does
    (`chat_vendor_rounds.applies_effort`); every other admitted turn is Claude's, on the
    CLI or the SDK, and both take it. A GPT row was offered None...Max while every one of
    its tool rounds ran reasoning-off."""
    from .. import chat_vendor_rounds

    def applies(model_id):
        vendor = chat_vendor_rounds.vendor_provider(project, model_id)
        return not vendor or chat_vendor_rounds.applies_effort(vendor)

    served = set(chat_runtimes(project))
    return sorted({d for i in _roster_ids() if applies(i) and (d := _runtime_of(i)) in served})
