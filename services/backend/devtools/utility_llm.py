"""The tool-free calls Varic makes for itself — summaries, extraction, the council, NL→SQL,
classify, a PR review — on the AI the project selected, never on one chosen for it.

SELECTION IS RESPECTED WHERE IT IS MADE. A call that has a selection of its own (a chat's
model, a workflow step's model) runs on that model's vendor; a call with none runs on the
PROJECT DEFAULT: the harness writer's vendor at the tier the call needs, or the writer itself
on the user's own server, which has one model and no ladder. Nothing selected is an honest
refusal that names "an AI provider" — no vendor is anyone's default (R577).

One election for every call (`route`), so the summary, the extraction and the review of one
project cannot land on three different vendors. Anthropic stays its own leg only because it
is paid two ways: its key over HTTP, or — for a project on this computer — its subscription
through the CLI (`subscription_llm`).
"""

from __future__ import annotations

from typing import NamedTuple

from ninja.errors import HttpError

from llm_core import budget, provider_target, vendor_complete
from llm_core import effort as effort_mod
from llm_core.providers.base import CompletionResult, _who
from llm_core.runtime.scrub import NO_AI  # every surface's refusal with no AI chosen (R577)

from . import model_catalog_gen as _catalog
from . import vendor_route
from .provider_gate import anthropic_only_refusal

#: An id no catalog names: refused, never handed to a vendor's credential.
UNKNOWN_MODEL = '{model} is not a model Varic knows.'
#: The tier prefix a seeded workflow step names instead of a vendor's model.
TIER_PREFIX = 'tier:'
_ANTHROPIC = 'anthropic'


class Route(NamedTuple):
    """Who serves one call: `provider` '' is the Anthropic leg (key or subscription)."""

    provider: str
    model: str


def writer(project, workspace=None) -> str:
    """The default's model — the harness writer — or '' when nothing is selected: the project's
    (its own harness, else its workspace's), or with no project the workspace's harness."""
    from . import api

    if project is None:
        from .harness import resolve as harness_resolve

        # The workspace's default on this plane: on this computer mine, then the team's.
        return str(
            (harness_resolve.workspace_default(None, workspace) or {}).get('worker_model') or ''
        )
    return str((api._harness_config(project) or {}).get('worker_model') or '')


def model_at(project, tier: str, selected: str = '', workspace=None) -> str:
    """The model a call runs on: `selected`'s vendor (the project default's when nothing is
    selected) at `tier`. A model whose vendor has no ladder is itself — the user's own server
    and a gateway list no tiers — and an id no catalog names is kept as chosen. '' when the
    project selected nothing. With no project, `workspace`'s default."""
    base = (selected or '').strip()
    if base.startswith(TIER_PREFIX):
        tier, base = base[len(TIER_PREFIX) :], ''
    base = base or writer(project, workspace)
    return _catalog.model_for_tier(tier, _catalog.provider_for(base)) or base


def chosen(project, value: str, tier: str) -> str:
    """`value` when it names a model — a selection is never re-tiered — else the project
    default at `tier` (or at the tier a `tier:` token names)."""
    v = (value or '').strip()
    return v if v and not v.startswith(TIER_PREFIX) else model_at(project, tier, v)


def route(project, model: str, surface: str) -> Route:
    """The vendor and model for one call, or a `VendorRefused` with the sentence: nothing
    selected, the vendor not switched on for `surface` here, or a pinned project the
    Anthropic leg may not spend for."""
    if not model:
        raise vendor_complete.VendorRefused('', NO_AI)
    if refusal := vendor_route.no_route(model, f'{surface} calls', surface):
        raise vendor_complete.VendorRefused(_catalog.provider_for(model), refusal)
    provider = vendor_route.elect(project, model, surface)
    if provider:
        resolved = vendor_route.model_for(provider, model)
        if not resolved:
            raise vendor_complete.VendorRefused(
                provider, f'{model} does not run on {_who(provider)}. Pick one of its models.'
            )
        return Route(provider, resolved)
    owner = _catalog.provider_for(model)
    if not owner:  # an id no catalog names is no vendor's -- least of all Anthropic's
        raise vendor_complete.VendorRefused('', UNKNOWN_MODEL.format(model=model))
    if owner != _ANTHROPIC:
        raise vendor_complete.VendorRefused(
            owner, f'{_who(owner)} is not switched on for {surface} on this server.'
        )
    if refusal := anthropic_only_refusal(project, surface):
        raise vendor_complete.VendorRefused(_ANTHROPIC, refusal)
    return Route('', model)


def vendor_call(
    project, r: Route, system: str, prompt: str, max_tokens: int, surface: str, workspace=None
):
    """One completion on a vendor route -> `CompletionResult`. A hosted vendor spends
    `max_tokens`. A per-project server spends what its window leaves, or — window unknown —
    the answer room plus what Test server measured the model thinks, with ONE larger retry
    when a thinking model spends that on thinking and writes nothing (`budget.server_budgets`)."""
    base_url, key = vendor_route.target(project, r.provider, model=r.model, workspace=workspace)
    budgets, clock = (max_tokens,), None
    if provider_target.is_per_project(r.provider):
        compat = vendor_route.served(project, workspace, model=r.model).get('compat')
        budgets, refusal = budget.server_budgets(
            max_tokens,
            budget.window_for(r.model, compat),
            budget.estimate(system, prompt),
            budget.thinking_spend(r.model, compat),
        )
        if refusal:
            raise vendor_complete.VendorRefused(r.provider, budget.NO_ROOM)
        clock = budget.timeout_for
    for n in budgets:
        try:
            return vendor_complete.complete(
                r.provider,
                r.model,
                key,
                prompt,
                system=system,
                max_tokens=n,
                base_url=base_url,
                effort=effort_mod.for_surface(surface, r.model),
                **({'timeout': clock(n)} if clock else {}),
            )
        except vendor_complete.SpentThinking:
            if n == budgets[-1]:
                raise


def asker(project, model: str, surface: str, workspace=None):
    """`ask(system, prompt, max_tokens) -> CompletionResult` for a route handler, with
    every refusal raised HERE as a 400, before any stream opens. With no project, paid as
    `workspace`'s chat pays (`chat_workspace`)."""
    from . import api, chat_workspace, subscription_llm

    where = {} if project is not None else {'workspace': workspace}
    try:
        r = route(project, model, surface)
        if r.provider:
            vendor_route.target(project, r.provider, model=r.model, **where)
            if vendor_route.needs_a_key(r.provider) and not vendor_route.vendor_key(
                project, r.provider, **where
            ):
                raise vendor_complete.VendorRefused(
                    r.provider,
                    f'This project has no {_who(r.provider)} credential connected — '
                    f'connect one in Settings → AI providers and retry.',
                )
    except vendor_complete.VendorRefused as exc:
        raise HttpError(400, str(exc)) from None

    if r.provider:

        def ask(system, prompt, max_tokens=1024):
            try:
                return vendor_call(project, r, system, prompt, max_tokens, surface, **where)
            except vendor_complete.VendorRefused as exc:
                raise HttpError(400, str(exc)) from None

        return ask
    if (
        subscription_llm.serves(project, r.model)
        if project is not None
        else chat_workspace.holds_subscription(workspace, r.model)
    ):
        subscription_llm.credential(project, workspace)

        def ask(system, prompt, max_tokens=1024):  # noqa: ARG001 -- the CLI takes no limit
            text, tin, tout = subscription_llm.complete(
                project, r.model, prompt, system=system, **where
            )
            return CompletionResult(text, r.model, tin, tout)

        return ask
    key = (
        api._resolve_anthropic_key(project)
        if project is not None
        else chat_workspace.claude_key(workspace)
    )

    def ask(system, prompt, max_tokens=1024):
        try:
            return vendor_complete.complete(
                _ANTHROPIC,
                r.model,
                key,
                prompt,
                system=system,
                max_tokens=max_tokens,
                effort=effort_mod.for_surface(surface, r.model),
            )
        except vendor_complete.VendorRefused as exc:
            raise HttpError(400, str(exc)) from None

    return ask
