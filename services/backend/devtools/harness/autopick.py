"""The first connect chooses the harness: a provider or a server connected where that holder has
no harness yet sets one, every role on what was just connected (owner ask 2026-10-23).

Whose: a project's own connect sets the project's harness; a workspace's sets, on the desktop,
MY harness for the hosted workspace this computer is on (`WorkspaceCredential.harness`), and on
the Varic server the team's (`Workspace.harness`, which the team pass carries to every desktop)
-- by `patch_workspace`'s rule: an admin's own harness, else the provider's BUILT-IN, else
nothing (a member's private harness never runs every member's work). A harness someone set is
never replaced, and removing what it runs on leaves it as is.

What: a key or sign-in -> the provider's first model in the catalog's order (no vendor first);
a server -> the model its saved Test passed, else its first model that passed. The harness is
the person's own on that model (one made once, then found again), the way "Use My model" makes
one.

The request that did it carries the model's name back (`HEADER`, set by `Announce`), so the page
can say so whichever surface connected.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from urllib.parse import quote

from .. import model_catalog_gen as catalog
from .. import providers
from .resolve import AGENT_MODEL_PERSONAS

HEADER = 'X-Varic-Harness-Set'
#: THE short-name rule, shared with the page (`shared_rules/short_names.json`).
RULE = json.loads((Path(__file__).parent.parent / 'shared_rules' / 'short_names.json').read_text())
_TAG = re.compile(RULE['tag'], re.I)


def short_name(model_id: str) -> str:
    """How a server's model reads ("mlx-community/Qwen3.6-35B-A3B-6bit" -> "Qwen3.6-35B")."""
    s = model_id.rsplit('/', 1)[-1]
    while (cut := _TAG.sub('', s)) != s and cut:
        s = cut
    return s or model_id


def short_names(ids: list[str]) -> dict[str, str]:
    """Each id's shown name; two that shorten alike show their full ids."""
    short = [short_name(i) for i in ids]
    return {i: (i if short.count(s) > 1 else s) for i, s in zip(ids, short, strict=True)}


def _vendor(provider: str) -> str:
    """A sign-in ('subscription', 'chatgpt') pays for the models of the provider it belongs to."""
    if provider not in providers.PERSONAL:
        return provider
    return next(
        p['id'] for p in providers.REGISTRY if any(m['kind'] == provider for m in p['methods'])
    )


def model_for(provider: str, endpoint: dict | None = None, tested: str = '') -> tuple[str, str]:
    """(model id, its name) a new harness runs on, or ('', '') for nothing runnable."""
    from credentials_core.checks import readiness

    if provider == catalog.ENDPOINT_PROVIDER:
        stored = endpoint or {}
        names = [tested] if tested else []
        names += [m for m in stored.get('models') or [] if m != tested]
        for name in names:
            if name and readiness.selectable(stored, name):
                listed = [str(m) for m in stored.get('models') or []]
                return f'{catalog.ENDPOINT_PREFIX}{name}', short_names(
                    [*listed, name] if name not in listed else listed
                )[name]
        return '', ''
    rows = catalog.models_for_provider(_vendor(provider))
    return (rows[0]['id'], rows[0].get('name') or rows[0]['id']) if rows else ('', '')


def _harness_on(user, model: str, name: str):
    from ..models import DevToolsHarness

    every = dict.fromkeys(AGENT_MODEL_PERSONAS, model)
    found = DevToolsHarness.objects.filter(
        owner=user, is_builtin=False, worker_model=model, review_model=model
    ).first()
    return found or DevToolsHarness.objects.create(
        id=uuid.uuid4().hex,
        name=name[:100],
        description='Chosen when you connected it. Change it in Settings › Harness.',
        owner=user,
        is_builtin=False,
        worker_model=model,
        review_model=model,
        premap_enabled=True,
        arch_review_enabled=True,
        agent_models=every,
    )


def _holder(project, workspace):
    """The row whose harness this connect may set and its field, or (None, '') when it is set."""
    from .. import this_computer
    from ..models import WorkspaceCredential

    if project is not None:
        return (project, 'harness') if project.harness_id is None else (None, '')
    if this_computer._desktop():
        row = WorkspaceCredential.of(workspace, create=True)
        return (row, 'harness') if row.harness_id is None else (None, '')
    return (workspace, 'harness') if workspace.harness_id is None else (None, '')


def _team_choice(request, workspace, provider: str, model: str, name: str):
    """The team's default as `patch_workspace` allows it: an admin's own harness, else the
    provider's BUILT-IN -- a member's private harness never runs everyone's work. None: skip."""
    from django.db.models import Q

    from ..models import DevToolsHarness, WorkspaceMembership

    admin = WorkspaceMembership.objects.filter(
        Q(role=WorkspaceMembership.Role.OWNER) | Q(role=WorkspaceMembership.Role.ADMIN),
        workspace=workspace,
        user=request.user,
        status=WorkspaceMembership.Status.ACTIVE,
    ).exists()
    if admin:
        return _harness_on(request.user, model, name)
    builtin = (providers.BY_ID.get(_vendor(provider)) or {}).get('builtin')
    return DevToolsHarness.objects.filter(pk=builtin, is_builtin=True).first() if builtin else None


def after_connect(
    request, provider: str, *, project=None, workspace=None, endpoint=None, tested=''
):
    """Set the holder's harness on what was just connected, when it has none."""
    row, field = _holder(project, workspace)
    if row is None:
        return
    model, name = model_for(provider, endpoint, tested)
    if not model:
        return
    if row is workspace:
        harness = _team_choice(request, workspace, provider, model, name)
        if harness is None:
            return
        name = harness.name if harness.is_builtin else name
    else:
        harness = _harness_on(request.user, model, name)
    setattr(row, field, harness)
    row.save(update_fields=[field])
    request.harness_set = name


class Announce:
    """Names on the response the harness a connect chose (`after_connect`), for the page's note."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        said = getattr(request, 'harness_set', '')
        if said:
            response[HEADER] = quote(said)
            response['Access-Control-Expose-Headers'] = HEADER
        return response
