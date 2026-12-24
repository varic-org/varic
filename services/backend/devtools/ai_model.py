"""The model a project or workspace runs on: `Project.model`, else its workspace's
`Workspace.model`; '' when neither names one.

Every picker opens on it, and any other model may be picked anywhere. Varic's own calls take
their provider from it: background calls its tiers (`utility_llm`), the rulebook scan its
`scan` role model, setup its `setup` ladder (`setup_models`). A server the user runs, or a
gateway, has no ladder: there the model itself runs.
"""

from __future__ import annotations

from llm_core.runtime.scrub import NO_AI

from . import model_catalog_gen as _catalog

#: The refusal for a project whose AI is nothing. Said by name; nothing is chosen in its place.
NO_MODEL = NO_AI

#: The longest model id a project or workspace stores (`Project.model`).
MODEL_MAX = 200


def of(project=None, workspace=None) -> str:
    """The project's model, else its workspace's; with no project, `workspace`'s."""
    if project is not None:
        own = (getattr(project, 'model', '') or '').strip()
        if own:
            return own
        workspace = getattr(project, 'workspace', None)
    return ((getattr(workspace, 'model', '') if workspace is not None else '') or '').strip()


def provider(project=None, workspace=None) -> str:
    """The provider of `of(...)`, '' when none is chosen or the catalog names no provider."""
    return _catalog.provider_for(of(project, workspace)) or ''


def providers(project=None, workspace=None) -> set:
    """`{provider}` the chosen model bills to, or the empty set: nothing chosen is never Claude."""
    found = provider(project, workspace)
    return {found} if found else set()


def scan_model(project) -> str:
    """The model a rulebook scan runs on: the chosen model's provider's `scan` role, or the
    model itself where that provider has no role ladder; '' with nothing chosen."""
    model = of(project)
    owner = _catalog.provider_for(model)
    if not owner:
        return ''
    if owner == _catalog.ENDPOINT_PROVIDER:
        return model
    return _catalog.model_for('scan', [owner]) or model


def scan_refusal(project) -> str:
    """Why no rulebook scan can run for this project at all ('' when one could): no model is
    chosen. A missing key, or a server model not yet through Test server, is not this: the scan
    waits for one."""
    return '' if _catalog.provider_for(scan_model(project)) else NO_MODEL


def endpoint_ready(project) -> bool:
    """A model server as a credential: the chosen model, when it is a server's, is on a stored
    server where it passed Test server (`credentials_core.checks.readiness`, D2); with any
    other model, whether a stored server exists at all."""
    from credentials_core.checks import readiness

    from .credresolve import pick_server, servers_for

    model = of(project)
    held = model if _catalog.provider_for(model) == _catalog.ENDPOINT_PROVIDER else ''
    server = pick_server([s for s, _ in servers_for(project)], held)
    return bool(server.get('base_url')) and (not held or readiness.selectable(server, held))
