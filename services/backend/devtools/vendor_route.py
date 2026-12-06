"""Which vendor serves a cloud call, where it goes, and what it spends.

THE CLOUD TWIN of `orchestrator.harness_endpoint.connection` + `chat_vendor_loop._target`,
and it exists for the reason `llm_core.endpoint_rows` already records for the listing half:
"each host reads its own shape and hands over names". The resolver in
`llm_core.providers.target` holds no host and takes VALUES; this module is the one place
that turns THIS plane's storage into those values — `base_url` / `auth_token` inside the
encrypted `endpoint` blob (the project's, else its workspace's), and the per-vendor
`provider_keys` map beside it. The orchestrator spells the same three facts as attributes on its project row.

ONE ANSWER PER QUESTION, which is why all four live together rather than beside their
callers. Before this module, cloud chat and the workflow agent step each held their own
copy of two of them and DISAGREED: `chat_vendor_rounds.vendor_api_key` raised a 400 for a
missing key while `agentbuilder.llm_vendor._vendor_key` returned '' silently, and chat
elected its vendor from the MODEL while the agent step elected from the PIN — a pin that
`model_catalog_gen.provider_pin_error` refuses to store for this vendor, so no agent step
could ever reach a project's own server whatever was lit.

A CAPABILITY, NEVER A NAME: whether a vendor is dialled per project is the registry's
`endpoint-target` row (`provider_target.resolve` reads it), and whether it may complete with
no credential is its `keyless` row. Nothing here compares a provider to a literal.
"""

from credentials_core.checks import readiness
from llm_core import budget, provider_target, vendor_complete

from . import model_catalog_gen as _catalog
from . import providers
from .provider_gate import pin_for


def served(project, workspace=None, *, model: str) -> dict:
    """The connected server this work dials -- the project's own, else its workspace's, else the
    team's (`credresolve.server_for`) -- `{}` when there is none. With no project, the
    workspace's. `model` is required: the server that serves it (`credresolve.ANY_MODEL`: any)."""
    from .credresolve import server_for

    return server_for(project, workspace=workspace, model=str(model or ''))


def connection(project, model: str, workspace=None) -> dict:
    """This project's connected server in the values `provider_target.resolve` takes.

    `model` names the model about to run, so the answer carries ITS window — the served
    context the connect measured for that model, the catalog's for a hosted row, or None.
    """
    stored = served(project, workspace, model=model)
    return {
        'base_url': str(stored.get('base_url') or ''),
        'token': str(stored.get('auth_token') or ''),
        'execution_mode': _plane(project),
        'tool_support': str(stored.get('tool_support') or ''),
        **budget.facts_for(model, stored.get('compat')),
    }


def untested(project, model, workspace=None) -> str:
    """The refusal for running `model` (`endpoint/<name>`, the id every surface carries for a
    model on the project's own server) when the connection has Test server results and this
    model has not passed (D2), else ''. Any other id, and a connection with no results,
    refuse nothing."""
    name = str(model or '')
    stored = served(project, workspace, model=name)
    # No server at all is its own refusal ("no server connected"), said by the resolver.
    if not name.startswith(_catalog.ENDPOINT_PREFIX) or not stored.get('base_url'):
        return ''
    return readiness.refusal(stored, name[len(_catalog.ENDPOINT_PREFIX) :])


def _plane(project) -> str:
    """The plane a server is dialled from: the project's; with no project (a workspace's
    chat or agent), this backend's -- the desktop app reaches a server on the person's own
    network exactly as a project on this computer does."""
    if project is not None:
        return getattr(project, 'execution_mode', '') or ''
    from credentials_core import LOCAL

    from . import local_box

    return LOCAL if local_box.on_this_computer() else ''


def vendor_key(project, provider, workspace=None) -> str:
    """The key for `provider` the project spends -- its own, else its workspace's (D3) -- ''
    when neither holds one. With no project, the named workspace's.

    Deliberately NO metered fallback: the cloud holds no platform key for these vendors,
    and a missing one must refuse by name rather than borrow (`target` does that below).
    """
    from .credresolve import model_key

    return str(model_key(provider, project, workspace=workspace) or '').strip()


def target(project, provider, *, needs_tools=False, model='', workspace=None, gated=True):
    """`(base_url, api_key)` for one cloud call — `VendorRefused` when the vendor is dialled
    per project and this one has no server connected, an address this plane may not reach,
    or — with `needs_tools` — a server that told the connect probe it cannot run a tooled
    turn. Ordinary vendors get `(None, their key)`, byte-identical to the call before this
    seam existed.

    `needs_tools` is the CALLER's fact, because only the caller knows whether tools are
    going on the wire this time. It defaults False, so a tool-free completion on a server
    that cannot tool still runs — the limit is about tools, and taking chat away to protect
    a workflow step would be the wrong half.

    `model` is the model about to run, and THIS is the one gate (G3, D2) every backend call
    that dials a project's own server passes through: a model there that has not passed Test
    server is refused with its sentence, whichever surface asked.

    On the desktop a key that is the team pass is spent at the hosted proxy, never at the
    vendor (`credresolve.team`)."""
    from .credresolve import route_for

    # `gated` False: the caller already holds the run to D2 (a runner's credential gate) and
    # names `model` only so the server that serves it is the one dialled.
    if gated and (refusal := untested(project, model, workspace)):
        raise vendor_complete.VendorRefused(provider, refusal)
    key = vendor_key(project, provider, workspace)
    base_url, key = provider_target.resolve(
        provider,
        key,
        needs_tools=needs_tools,
        # THIS model's connect facts: without it `accepts` read the record for no model and
        # was always empty, so no switch the connect found ever reached the wire.
        **connection(project, model, workspace),
    )
    # The team pass is spent at the hosted proxy, never at the vendor (`credresolve.team`).
    return (base_url or route_for(provider, key, root=True) or None), key


def needs_a_key(provider) -> bool:
    """Whether a missing credential for `provider` is a refusal, read off the registry row.

    The `keyless` capability, never a name: a llama-server started without `--api-key` is a
    supported configuration, and the shared "no credential connected" refusal must not fire
    on it. `vendor_complete`/`vendor_tools` already apply the same rule at the wire; callers
    read it here when they owe the user the refusal BEFORE a stream opens.
    """
    row = vendor_complete.REGISTRY.get(provider)
    return row is None or not row.can('keyless')


def no_route(model, surface: str, lit: str = '') -> str:
    """Why `model` cannot run on `surface`, '' when that is not this function's business: it
    is a gateway namespace's id (`model_catalog_gen.NAMESPACES`), which parses on every plane
    and which this surface does not route. Each surface asks at its own door, before anything
    is stored.

    `lit` is the surface's dark-launch key (`elect`'s `surface`), named by a surface the owned
    HTTP loop serves: with the gateway among `enabled_providers()` and `lit` among
    `http_surfaces()` the id runs there, and nothing is refused (R272). A surface that names
    none has no route at all."""
    provider = _catalog.provider_for(model or '')
    if provider not in _catalog.NAMESPACES:
        return ''
    if (
        lit
        and provider in vendor_complete.enabled_providers()
        and lit in vendor_complete.http_surfaces()
    ):
        return ''
    return (
        f"{model} is a model on {providers.label(provider)}, which {surface} can't reach "
        'yet — choose another model. No other model is run in its place.'
    )


def step_refusal(model) -> str:
    """`no_route` at the workflow agent step's door: what a save refuses, and what the step's
    picker is told it may offer (`api.chat_modes.agent_runtimes`)."""
    return no_route(model, 'agent steps', 'agent')


def elect(project, model: str, surface: str) -> str:
    """The vendor that serves this call, or '' for the Anthropic path (incl. its refusals).

    THE MODEL DECIDES — the question the desktop has always answered this way
    (`orchestrator.chat_vendor_loop.vendor_loop_serves`), and the reason this is one
    function rather than two: cloud chat already elected from the model while the agent
    step elected from the pin, so the same project and the same picked model got two
    different vendors depending on which node ran.

    THE PIN KEEPS EXACTLY TWO WORDS, both cases where the model has not answered:
      1. an id no catalog carries (a BYO id) — `provider_for` is None and the owner's
         explicit vendor choice is the only signal there is;
      2. an ANTHROPIC model on a project pinned elsewhere — `provider_gate` forbids that
         project from spending Anthropic at all, so the pinned vendor serves it instead.

    DARK on two keys (R272): the vendor must be in `enabled_providers()` AND `surface` in
    `http_surfaces()`. Unlit, this answers '' and every existing refusal fires unchanged.
    """
    pin = pin_for(project)
    provider = _catalog.provider_for(model) or pin
    if provider == 'anthropic' and pin and pin != 'anthropic':
        provider = pin
    if (
        provider
        and provider != 'anthropic'
        and provider in vendor_complete.enabled_providers()
        and surface in vendor_complete.http_surfaces()
    ):
        return provider
    return ''


def model_for(provider: str, configured: str) -> str:
    """The model id this call runs on, or '' when the vendor has no honest answer and the
    caller must refuse in its own words.

    A model that BELONGS to the vendor passes through untouched — that is R355, and for a
    per-project vendor the namespace in the id is what says so (`endpoint/<name>` is minted
    only by our own connect route). Anything else is a foreign id, and only a vendor with a
    tier ladder has something to put in its place.

    A SERVER THE USER RUNS HAS NO LADDER, and that falls out of the catalog rather than
    needing a branch: `models_for_provider('endpoint')` is [] by construction — a generated,
    byte-identical-across-four-trees artifact cannot hold a row whose existence depends on
    which project is asking — so `model_for_tier` answers None and `or ''` is the refusal.
    (A capability read here — `provider_target.is_per_project` — was written first and then
    measured: reverting it changed no outcome, because a per-project vendor structurally has
    no tier rows. A branch that cannot fire is worse than the rule written down.) The old
    code handed that same None to the wire as the step's model, which is how a turn ran on
    no model at all. Widening the catalog is not on the table — `model_catalog_gen` argues
    that where it refuses the pin.
    """
    value = (configured or '').strip()
    if _catalog.provider_for(value) == provider or any(
        m['id'] == value for m in _catalog.models_for_provider(provider)
    ):
        return value
    return _catalog.model_for_tier('mid', provider) or ''
