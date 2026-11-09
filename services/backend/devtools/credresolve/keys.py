"""Every model key a unit of work may spend, by provider: THE resolver (CONTRACT.md D3).

Per provider, the project's own key, else its workspace's, else -- on the desktop -- the
active hosted workspace's team key through its pass (`team`), else none -- and the caller leaves
the work queued with `no_credential`. Never a sibling project's key. `project` may be None:
work with no project (an agent, a chat) spends the workspace's keys alone.

Anthropic is resolved through `facade` (it is an identity on a `Connection`); the other
providers come out of the `ProjectCredential` / `WorkspaceCredential` blobs. Both layers are
read the same way, so "which key acts" has one answer for the model picker, the claim gate,
the runner's credential fetch, the LLM proxy and an agent's login.

Every read degrades to "absent" rather than raising: this is on the claim-gate path (R127),
and a key that cannot be read is a key the project does not effectively have.
"""

from __future__ import annotations

import logging

from credentials_core import ANTHROPIC, CLOUD, resolve

from .facade import spends_own, workspace_of
from .store import DjangoCredentialStore
from .team import ENDPOINT, TEAM, team_layer, team_server

log = logging.getLogger(__name__)

PROJECT = 'project'
WORKSPACE = 'workspace'
#: `Project.ai_source`'s word for a project that spends its own accounts first.
PROJECT_OWN = 'own'


def _anthropic(store, project) -> str | None:
    try:
        found = resolve(store, project, ANTHROPIC, CLOUD)
    except Exception:
        log.warning('an anthropic credential is unreadable -- treating as absent')
        return None
    return found.value if found else None


def _layers(project, workspace):
    """(source, extra-keys row, store), workspace first so the project's layer overwrites. On
    this computer a project of another hosted workspace has no workspace layer (`rungs`)."""
    from .. import this_computer
    from ..models import WorkspaceCredential

    workspace = workspace_of(project, workspace)
    if workspace is not None and this_computer.belongs(project):
        yield WORKSPACE, WorkspaceCredential.of(workspace), DjangoCredentialStore(None, workspace)
    if spends_own(project):
        yield PROJECT, getattr(project, 'credential', None), DjangoCredentialStore(project)


def resolved_keys(project=None, *, workspace=None, agent=None) -> dict[str, tuple[str, str]]:
    """{provider: (key, 'project' | 'workspace' | 'team')} -- which key acts, and whose it is.
    The team pass is the lowest step and exists only on the desktop (`team`); `agent` is the
    just-me agent work with no project runs for, whose tag that step needs."""
    out = {provider: (key, TEAM) for provider, key in team_layer(project, agent).items()}
    for source, row, store in _layers(project, workspace):
        layer = dict(row.extra_provider_keys) if row is not None else {}
        if anthropic := _anthropic(store, project):
            layer[ANTHROPIC] = anthropic
        out.update({provider: (key, source) for provider, key in layer.items() if key})
    return out


def own_keys(project) -> dict[str, str]:
    """{provider: key} the project holds ITSELF -- never its workspace's or the team pass's, so a
    project's own-keys list never shows another layer's key as the project's."""
    return {
        p: key for p, (key, whose) in resolved_keys(project).items() if key and whose == PROJECT
    }


def key_sources(project=None, workspace=None) -> dict[str, str]:
    """{provider: 'project' | 'workspace' | 'team'}: whose key acts; {} with neither in scope.
    A Claude subscription or ChatGPT sign-in on this computer is just me ('workspace'), and
    covers its vendor ahead of the team (none is read on hosted)."""
    from .facade import subscription_token_for

    if project is None and workspace is None:
        return {}
    out = {p: source for p, (_, source) in resolved_keys(project, workspace=workspace).items()}
    signed_in = {
        ANTHROPIC: subscription_token_for(project, workspace=workspace),
        'openai': chatgpt_auth_for(project, workspace=workspace),
    }
    for provider, login in signed_in.items():
        if login and out.get(provider) in (None, TEAM):
            out[provider] = WORKSPACE
    return out


def model_keys(project=None, *, workspace=None, agent=None) -> dict[str, str]:
    """{provider: key} the work spends: the project's own per provider, else the workspace's.
    The shape the runner and the box consume (D7: a provider needs no schema change)."""
    found = resolved_keys(project, workspace=workspace, agent=agent)
    return {p: key for p, (key, _) in found.items()}


def model_key(provider: str, project=None, *, workspace=None) -> str | None:
    """One provider's acting key, or None to leave the work queued."""
    return model_keys(project, workspace=workspace).get(provider) or None


def chatgpt_holder(project=None, *, workspace=None):
    """The row whose ChatGPT sign-in acts: the project's own, else its workspace's; None.
    Never on hosted (`PERSONAL_LOGINS_STORE` off): a sign-in is just me, on this computer, and
    one stored before that rule is not read out either."""
    from django.conf import settings

    if not settings.PERSONAL_LOGINS_STORE:
        return None
    for _, row, _ in reversed(list(_layers(project, workspace))):
        if row is not None and row.chatgpt_auth:
            return row
    return None


#: `server_for(model=ANY_MODEL)`: the question is "is a server connected", not "which runs this".
ANY_MODEL = ''


def servers_for(
    project=None, *, workspace=None, agent=None, own_only=False
) -> list[tuple[dict, str]]:
    """EVERY connected server the work may dial, in the order it is tried, each with whose it is
    ('project' | 'workspace' | 'team'): the project's own, its workspace's, the team's.
    `own_only`: the project's own alone (hosted with no box unit: a team key never leaves)."""
    out = [
        (stored, source)
        for source, row, _ in reversed(list(_layers(project, workspace)))
        if (stored := _connected(row)) and (not own_only or source == PROJECT)
    ]
    team = None if own_only else team_server(project, agent)
    return out + ([(team, TEAM)] if team else [])


def pick_server(servers: list[dict], model: str) -> dict:
    """THE rule for which of `servers` (in order) runs `model` (`endpoint/<name>` or the bare
    name): the first where it passed Test server, else the first that lists it, else the first;
    `ANY_MODEL`: the first. {} for none."""
    from credentials_core.checks import readiness

    name = str(model or '').removeprefix(f'{ENDPOINT}/')
    if name:
        serving = [s for s in servers if name in (s.get('models') or [])]
        ready = next((s for s in serving if readiness.selectable(s, name)), None)
        if ready is not None or serving:
            return ready if ready is not None else serving[0]
    return servers[0] if servers else {}


def server_for(project=None, *, workspace=None, agent=None, model: str, own_only=False) -> dict:
    """The model server the work dials (`ModelSecrets.endpoint`), picked from `servers_for` by
    `pick_server`; {} when none is connected. A whole connection, never a mix: the address and
    its key live and die together. A blob of the wrong shape reads as none (fail closed).
    `model` is REQUIRED -- a model only the team's server serves runs there, through the proxy,
    though this computer has one of its own. `ANY_MODEL`: the first."""
    servers = servers_for(project, workspace=workspace, agent=agent, own_only=own_only)
    return pick_server([s for s, _ in servers], model)


def own_server(project) -> dict:
    """The project's own model server alone -- never its workspace's or the team's; {}."""
    return _connected(getattr(project, 'credential', None)) if spends_own(project) else {}


def _connected(row) -> dict:
    stored = row.endpoint if row is not None else {}
    return stored if isinstance(stored, dict) and stored.get('base_url') else {}


def holds_own(project) -> bool:
    """Whether the project itself holds any model account: an Anthropic key or subscription,
    another vendor's key, a ChatGPT sign-in or a model server."""
    from .store import _connection_model, scope_q

    row = getattr(project, 'credential', None)
    if row is not None and (row.provider_keys_enc or row.chatgpt_auth_enc or row.endpoint_enc):
        return True
    own = getattr(project, 'own_anthropic', None)  # a listing's annotation: no query each
    if own is not None:
        return own
    return _connection_model().objects.filter(scope_q(project), integration=ANTHROPIC).exists()


def ai_source(project) -> str:
    """'own' or 'workspace': the project's choice, else what it holds (`Project.ai_source`)."""
    return project.ai_source or (PROJECT_OWN if holds_own(project) else WORKSPACE)


def model_access_of(project) -> str:
    """How the project pays for Claude: its `model_access`, except on its workspace's AI
    (`ai_source`), where the workspace's accounts decide -- the chosen kind when the workspace
    holds it, else the other kind it holds, else the team's API key: just me before the team,
    so a Claude sign-in here beats the team pass. Hosted stores no subscription token, so there
    a local record's choice (the machine's own Claude login) stands."""
    from django.conf import settings

    from .facade import resolved_subscription

    chose = project.model_access
    if ai_source(project) != WORKSPACE or not settings.MODEL_ACCESS_SUBSCRIPTION_STORE:
        return chose
    # The key chain every spender reads (`model_key`), and whose key it is.
    key_from = resolved_keys(project).get(ANTHROPIC, ('', None))[1]
    holds = {
        'subscription': resolved_subscription(None, workspace=workspace_of(project)) is not None,
        'api_key': key_from == WORKSPACE,
    }
    if holds.get(chose):
        return chose
    if held := next((kind for kind, held in holds.items() if held), None):
        return held
    return 'api_key' if key_from == TEAM else chose


def use_own_keys(project) -> None:
    """A key saved on the project itself: from now on it spends its own (`Project.ai_source`)."""
    type(project).objects.filter(pk=project.pk).update(ai_source='own')
    project.ai_source = 'own'


def chatgpt_auth_for(project=None, *, workspace=None) -> str:
    """The ChatGPT sign-in that acts (`chatgpt_holder`), '' when none."""
    row = chatgpt_holder(project, workspace=workspace)
    return row.chatgpt_auth if row is not None else ''


def held_providers(project=None, *, workspace=None) -> set[str]:
    """Every vendor a model account acts for here: a key, a Claude subscription (anthropic), a
    ChatGPT sign-in (openai) or a model server ('endpoint'). Empty is "nothing connected"."""
    from ..model_catalog_gen import ENDPOINT_PROVIDER
    from .facade import subscription_token_for

    held = set(model_keys(project, workspace=workspace))
    if subscription_token_for(project, workspace=workspace):
        held.add(ANTHROPIC)
    if chatgpt_auth_for(project, workspace=workspace):
        held.add('openai')
    if server_for(project, workspace=workspace, model=ANY_MODEL):
        held.add(ENDPOINT_PROVIDER)
    return held


def holds_any_ai(project=None, *, workspace=None) -> bool:
    """Whether any model account acts here, of any vendor (`held_providers`). False is
    "nothing connected", said without a vendor."""
    return bool(held_providers(project, workspace=workspace))


def project_holding_ai(workspace) -> tuple | None:
    """Where an AI went when the workspace itself holds none: the first live project in
    `workspace` spending a model account of its own, with one vendor it holds, in registry
    order -- (project, provider), or None. Read-only; for the refusal that names it."""
    from .. import this_computer
    from ..models import Project
    from ..providers import ids

    rows = this_computer.visible(
        Project.objects.filter(workspace=workspace, deleted_at__isnull=True)
    ).order_by('pk')
    for project in rows:
        if not holds_own(project):
            continue
        own = held_providers(project) - held_providers(None, workspace=workspace)
        provider = next((p for p in ids() if p in own), None)
        if provider:
            return project, provider
    return None
