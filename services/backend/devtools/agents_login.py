"""An agent's login, from where it runs (`execution.Context`): the project's credentials then
its workspace's, or -- with no project -- the workspace's alone (CONTRACT.md D3)."""

from __future__ import annotations

import httpx
from django.core.cache import cache

from agents_core import login as logins
from agents_core import models as agent_models
from credentials_core.checks import readiness

from . import local_box, providers
from . import model_catalog_gen as catalog
from .credresolve import PROJECT, TEAM, model_keys, resolved_keys, route_for, team_workspace

LABELS = {p['id']: p['label'] for p in providers.REGISTRY}
MODELS_TTL_S = 15 * 60


def _server(ctx, model: str) -> dict:
    """The server an agent's model runs on: the one that serves `model` (`server_for`);
    `ANY_MODEL`, the first connected."""
    from .credresolve import server_for

    return server_for(ctx.project, workspace=ctx.workspace, agent=ctx.agent, model=model or '')


def _servers(ctx) -> list[dict]:
    from .credresolve import servers_for

    return [s for s, _ in servers_for(ctx.project, workspace=ctx.workspace, agent=ctx.agent)]


def _subscription(ctx) -> str:
    """The Claude subscription, only on this computer: the one the project chose to run on, or,
    with no project, the one stored for the workspace."""
    from . import api
    from .credresolve import subscription_token_for

    if not ctx.runs_here or (ctx.project is not None and not api._spends_subscription(ctx.project)):
        return ''
    return subscription_token_for(ctx.project, workspace=ctx.workspace) or ''


def _chatgpt(ctx, renew=False) -> str:
    from . import agents_chatgpt

    return (agents_chatgpt.fresh if renew else agents_chatgpt.stored)(ctx.project, ctx.workspace)


def _whose(ctx, source: str) -> str:
    """Whose login acts, in the words the app shows. On hosted there is no just-me step, so
    the workspace's key is its team's; on this computer it is just me."""
    if source == PROJECT:
        return 'This project'
    if source == TEAM:
        return f'{(team_workspace() or {}).get("name") or "The"} team'
    if local_box.on_this_computer():
        return 'Just me'
    return f'{ctx.workspace.name} team'


#: What a login made by signing in (a Claude subscription, a ChatGPT sign-in) is called: it acts
#: on this computer only, never in the cloud.
SIGN_IN = 'this computer’s sign-in'


def available(ctx) -> list[dict]:
    keys = resolved_keys(ctx.project, workspace=ctx.workspace, agent=ctx.agent)
    signed_in = [
        p for p, login in (('anthropic', _subscription(ctx)), ('openai', _chatgpt(ctx))) if login
    ]
    whose = {p: _whose(ctx, source) for p, (_, source) in keys.items()}
    whose.update(dict.fromkeys(signed_in, SIGN_IN))  # a sign-in acts ahead of any key
    own = [*(p for p, (_, source) in keys.items() if source == PROJECT), *signed_in]
    names = [*own, *(['endpoint'] if _server(ctx, '').get('base_url') else []), *keys]
    preferred = _default(ctx, names)
    return [{'id': n, 'label': LABELS['endpoint'] if n == 'endpoint' else f'{LABELS.get(n, n)} · {whose[n]}',
             'harness': providers.BY_ID[n]['harness'], 'sign_in': n in signed_in,
             'default': n == preferred}
            for n in dict.fromkeys(names) if n in providers.BY_ID]  # fmt: skip


def _default(ctx, found=()) -> str:
    """The default's vendor (the harness writer's: the project's, or with no project the
    workspace's), '' when none is chosen -- the login an agent with no provider runs on.
    A gateway (a reserved namespace) is that default only while its provider is shown and it
    is the one login in `found`: beside a login the workspace already had, an agent runs on
    the gateway because it names it, never because the default moved."""
    from .utility_llm import writer

    provider = catalog.provider_for(writer(ctx.project, ctx.workspace)) or ''
    if provider not in catalog.NAMESPACES:
        return provider
    alone = set(found) == {provider} and not providers.BY_ID[provider]['hidden']
    return provider if alone else ''


def no_login(ctx, provider: str, whose: str = 'This agent') -> str:
    """Why an agent has nothing to run on, and what to do: its provider has no login; or it
    names none and there is no default to follow (`_default`); or nothing is connected."""
    if provider:
        return (f'{whose} has no {LABELS.get(provider, provider)} login. Connect one in '
                'Settings → AI providers, or pick another provider.')  # fmt: skip
    if available(ctx):
        return ('This agent has no provider chosen, and the default model is not on one it '
                'can follow. Pick a provider for this agent in its settings.')  # fmt: skip
    return 'This agent has no AI provider to run on. Connect an AI provider in Settings → AI providers.'


def offered(ctx) -> list[dict]:
    """What the agent form offers: every login here but a hidden provider's (`providers.hidden`).
    An agent already on one keeps running on it (`pick` reads `available`)."""
    shown = {p['id'] for p in providers.visible()}
    return [p for p in available(ctx) if p['id'] in shown]


def pick(ctx, provider: str) -> str:
    """The agent's provider; with none, the default's (the harness writer's: the project's, or
    with no project the workspace's) when it can log in to it, else '' (refused) — never a
    vendor because of list order."""
    found = [p['id'] for p in available(ctx)]
    if provider:
        return provider if provider in found else ''
    preferred = _default(ctx, found)
    return preferred if preferred in found else ''


#: A sign-in is the person's own account: it runs agents on the computer it was made on only.
SIGN_IN_HERE_ONLY = (
    'A {name} sign-in runs agents on this computer only. For an agent on a worker, add an API key '
    'in Settings → AI providers, or pick another provider.'
)
NOT_RELAYED = '{name} cannot be reached from a worker yet. Pick another provider for this agent.'


def _sign_in(ctx, provider) -> str:
    """The name of the sign-in held for `provider` where `ctx` runs, '' when none."""
    from . import agents_chatgpt
    from .credresolve import subscription_token_for

    if provider == 'openai':
        return 'ChatGPT' if agents_chatgpt.stored(ctx.project, ctx.workspace) else ''
    held = subscription_token_for(ctx.project, workspace=ctx.workspace)
    return 'Claude' if provider == 'anthropic' and held else ''


def for_box(ctx, provider: str, renew: bool = True, work=None, model: str = '') -> dict | None:
    """What a box builds the login from (agent_unit._login); None when there is none.
    `renew`: a ChatGPT sign-in close to expiry is renewed first (a network call).

    Off this computer no credential leaves Varic (R435): `work`, the unit the login is for, is
    handed a job token on Varic's relay instead (`_relayed`), and a Claude or ChatGPT sign-in is
    refused (ValueError) -- it never runs on a box."""
    provider = pick(ctx, provider)
    here = ctx.runs_here
    if provider == 'endpoint':
        server = _server(ctx, model)
        given = {'provider': 'endpoint',
                 'endpoint': {'base_url': server['base_url'], 'token': server.get('auth_token', ''),
                              'wire': (server.get('compat') or {}).get('wire', '')}}  # fmt: skip
    elif here and provider == 'anthropic' and (token := _subscription(ctx)):
        return {'provider': provider, 'oauth': token}
    elif here and provider == 'openai' and (auth := _chatgpt(ctx, renew)):
        return {'provider': provider, 'codex_auth': auth}
    elif (
        key := model_keys(ctx.project, workspace=ctx.workspace, agent=ctx.agent).get(provider)
        if provider
        else ''
    ):
        # On the desktop the team pass is spent at the hosted proxy, never at the vendor.
        base_url = route_for(provider, key)
        given = {'provider': provider, 'key': key, **({'base_url': base_url} if base_url else {})}
    elif not here and (name := _sign_in(ctx, provider)):
        raise ValueError(SIGN_IN_HERE_ONLY.format(name=name))
    else:
        return None
    return given if here or work is None else _relayed(work, given)


def _relayed(work, given: dict) -> dict:
    """{provider, llm_token, llm_base_urls} (plus the server's wire): a job token for this unit on
    Varic's relay, which swaps the real key in. `VARIC_BOX_LLM_PROXY=0` turns R435 off and hands
    the box the credential itself."""
    from django.conf import settings

    from . import llm_tokens

    if not settings.VARIC_BOX_LLM_PROXY:
        return given
    provider = given['provider']
    if provider not in llm_tokens.PROXIED:
        raise ValueError(NOT_RELAYED.format(name=LABELS.get(provider, provider)))
    out = {'provider': provider, 'llm_token': llm_tokens.mint(work, [provider]),
           'llm_base_urls': {provider: llm_tokens.base_urls()[provider]}}  # fmt: skip
    if provider == 'endpoint':
        out['wire'] = given['endpoint']['wire']
    return out


def untested(ctx, provider, model) -> str:
    """An agent on its own server may run only a model that passed Test server there (D2); ''
    for every other provider."""
    if provider != 'endpoint' or not model:
        return ''
    server = _server(ctx, model)
    return readiness.refusal(server, model) if server.get('base_url') else ''


def thinks(ctx, model) -> bool:
    """Test server saw this model on the user's own server think before answering."""
    return bool(model) and model in readiness.thinking(_server(ctx, model))


def check_choice(agent, fields=None) -> None:
    """The model an agent is saved with, when the save sets its model or provider: any vendor's id
    as typed, listed or not -- a wrong one fails when it runs, with the provider's error -- but one
    word, on a gateway the gateway's own id, and on its own server only a model that passed Test
    server there (D2)."""
    if fields is not None and not {'model', 'provider'} & set(fields):
        return
    if fields is not None and _unchanged(agent):  # the form sends the whole draft
        return
    if any(c.isspace() for c in agent.model or ''):
        raise ValueError('A model ID has no spaces.')
    from . import execution

    ctx = execution.of_agent(agent)
    provider = pick(ctx, agent.provider) or agent.provider
    check_gateway_id(provider, agent.model)
    if refusal := untested(ctx, provider, agent.model):
        raise ValueError(refusal)


def check_gateway_id(provider, model) -> None:
    """An agent keeps the gateway's own id, `<vendor>/<model>`, beside its provider: the
    `<provider>/<vendor>/<model>` form other surfaces store would be sent on as it is. Asked of
    the model it is saved with and of the one a chat picks for a turn."""
    if provider not in catalog.NAMESPACES or not model:
        return
    name = LABELS.get(provider, provider)
    if catalog.typed(model) and catalog.provider_for(model) == provider:
        raise ValueError(f'Give the {name} model ID without "{provider}/" in front.')
    if not catalog.typed(f'{provider}/{model}'):
        raise ValueError(f'A model ID on {name} is vendor/model, as {name} lists it.')


def _unchanged(agent) -> bool:
    """A saved agent's model and provider are what is stored: a rename never re-asks Test server."""
    return (
        type(agent).objects.filter(pk=agent.pk, model=agent.model, provider=agent.provider).exists()
    )


def tested(ctx) -> list[str]:
    """The models on the agent's servers (its own, then the team's) that passed Test server
    there, in the order tested."""
    found = [m for s in _servers(ctx) for m in readiness.tested(s) if readiness.selectable(s, m)]
    return list(dict.fromkeys(found))


def _login(ctx, provider, model=''):
    given = for_box(ctx, provider, model=model)
    if not given:
        raise ValueError(no_login(ctx, provider))
    if given['provider'] == 'endpoint':
        server = given['endpoint']
        return logins.endpoint(server['base_url'], server['token'], '', server.get('wire', ''))
    if given.get('codex_auth'):
        return logins.Login('codex', 'openai', files={'auth.json': given['codex_auth']})
    if given.get('oauth'):
        return logins.Login('claude', 'anthropic', {'CLAUDE_CODE_OAUTH_TOKEN': given['oauth']})
    return logins.from_key(given['provider'], given['key'], given.get('base_url', ''))


def list_models(ctx, provider: str, refresh: bool = False) -> dict:
    """The models the agent's login can run. A ChatGPT sign-in lists only what the plan offers, and
    keys its own cache entry, so signing in or out shows the new list at once."""
    login = 'chatgpt' if provider == 'openai' and _chatgpt(ctx) else 'key'
    scope = f'p{ctx.project.id}' if ctx.project is not None else f'w{ctx.workspace.id}'
    key = f'agents:models:{scope}:{provider}:{login}'
    found = None if refresh else cache.get(key)
    servers = _servers(ctx) if provider == 'endpoint' else []
    if found is None and provider == 'endpoint':
        # Every server's SAVED listing, in the order they are tried: only a model Test server
        # passed is pickable (D2), and a Test reads the server's list again -- so a model loaded
        # since shows once it is tested, never from a live fetch here (`source: stored`).
        from django.utils import timezone

        names = dict.fromkeys(str(n) for s in servers for n in s.get('models') or [])
        found = {'models': [{'id': n, 'name': n} for n in names], 'source': 'stored',
                 'fetched_at': timezone.now().isoformat()}  # fmt: skip
    if found is None:
        try:
            models = [
                m for m in agent_models.fetch(_login(ctx, provider)) if agent_models.usable(m['id'])
            ]
            source = 'live'
        except (httpx.HTTPError, KeyError, NotImplementedError):
            models, source = [], 'catalog'
        if not models:
            models = [
                {'id': m['id'], 'name': m['name']} for m in catalog.models_for_provider(provider)
            ]
            source = 'catalog'
        from django.utils import timezone

        found = {'models': models, 'source': source, 'fetched_at': timezone.now().isoformat()}
        cache.set(key, found, MODELS_TTL_S)
    models = found['models']
    if provider == 'endpoint':
        # Listed but not passed Test server: shown, not pickable (D2).
        # One read of the servers; each model judged on the one that runs it (`pick_server`).
        from .credresolve import pick_server

        blocked = {
            m['id'] for m in models if readiness.blocked(pick_server(servers, m['id']), [m['id']])
        }
        models = [{**m, 'capabilities': [readiness.CAPABILITY]} if m['id'] in blocked else m
                  for m in models]  # fmt: skip
    return {
        **found,
        'models': models,
        'curated': agent_models.curated(provider, found['models'], catalog.MODEL_CATALOG),
    }
