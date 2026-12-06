"""Which model sets up THIS project: the provider that writes its code, never a fixed vendor.

A project says which AI builds it (its harness). Setup is part of building it, so it runs on
the provider of the harness's WRITER -- `worker_model` -- and takes that provider's models
from the one shared rule (`llm_core.catalog.ladder`): the middle tier to start, the same
provider's best when it keeps failing. A crew that mixes vendors (Claude writes, ChatGPT
reviews) sets up on the one that writes. A project on its own endpoint, or on a gateway's
model, sets up on the model it named.

It never falls back to another vendor: a project that chose ChatGPT and has no OpenAI key
does not quietly run on a Claude key that happens to be stored. It stops, and says which key
is missing.
"""

from __future__ import annotations

from llm_core.catalog import ladder
from llm_core.catalog import model_catalog_gen as _catalog

from . import providers

#: The providers by their full names.
VENDOR = {p['id']: p['long_label'] for p in providers.REGISTRY}


def _writer(project) -> str:
    from . import api

    return str((api._harness_config(project) or {}).get('worker_model') or '')


def provider_of(project) -> str:
    """The provider that writes this project's code, '' when its AI names no writer we know:
    nothing selected is never read as Claude."""
    return _catalog.provider_for(_writer(project)) or ''


def refusal(project) -> str:
    """Why setup cannot run for this project at all, '' when it can be tried: no model is
    selected. A missing key or an untested server model is not this: setup waits for one
    (`host_work_gate.credential_missing`)."""
    from .api.core_harness import NO_MODEL

    return '' if provider_of(project) else NO_MODEL


def is_server(provider: str) -> bool:
    return provider == _catalog.ENDPOINT_PROVIDER


def server_missing(project) -> str:
    """'' when the writer's server is stored and the writer passed Test server there (D5),
    else the sentence. Only the writer: setup runs on nothing else."""
    from llm_core.providers.base import NO_SERVER_CONNECTED

    from . import vendor_route

    if not vendor_route.served(project, model=models_for(project)['model']).get('base_url'):
        return NO_SERVER_CONNECTED
    return vendor_route.untested(project, models_for(project)['model'])


def endpoint_for(project, *, with_address: bool) -> dict:
    """The writer's server as setup's own loop dials it: what the connect found about it,
    and -- `with_address` -- where it is and its key. A box under the proxy gets no address:
    it dials Varic's relay on a job token (`llm_tokens`), and the key never leaves Varic."""
    from . import vendor_route

    conn = vendor_route.connection(project, models_for(project)['model'])
    out = {
        'wire': conn['wire'],
        'accepts': list(conn['accepts']),
        'tool_support': conn['tool_support'],
        'window': conn['window'],
        'execution_mode': conn['execution_mode'],
    }
    return {**out, 'base_url': conn['base_url'], 'token': conn['token']} if with_address else out


def models_for(project) -> dict:
    """`{provider, model, stronger}` for a setup run of this project. A provider with no tier
    ladder (a server the user runs, a gateway) sets up on the very model the writer names."""
    provider = provider_of(project)
    model, stronger = ladder.ladder('setup', [provider])
    if provider and not model:
        return {'provider': provider, 'model': _writer(project), 'stronger': ''}
    return {'provider': provider, 'model': model, 'stronger': stronger}


def key_for(project, provider: str) -> dict:
    """`{provider: key}` for a provider that is not Claude -- the project's own, else its
    workspace's -- or {} when neither holds one (Claude's credential travels as its own
    fields: a subscription token is not a key)."""
    from .credresolve import model_key

    if provider in ('anthropic', 'endpoint'):
        return {}
    key = str(model_key(provider, project) or '').strip()
    return {provider: key} if key else {}


#: A project signed in with ChatGPT that a box runs: the sign-in stays off the box (R435).
CHATGPT_HERE_ONLY = (
    'A ChatGPT sign-in runs tickets and setup only for a project on your computer, and a worker '
    'runs this one. Add an OpenAI API key in Settings → AI providers.'
)


def key_missing(project, provider: str) -> str:
    """'' when the project holds what setup spends on `provider` (not Claude, not its own
    server): for OpenAI on this computer its ChatGPT sign-in if it has one, else its own key."""
    from . import agents_chatgpt

    if key_for(project, provider) or (provider == 'openai' and agents_chatgpt.spends(project)):
        return ''
    if provider == 'openai' and agents_chatgpt.stored(project):
        return CHATGPT_HERE_ONLY
    return (
        f'{VENDOR.get(provider, provider)} is not connected for this project yet. Add its key to '
        'the project or its workspace and setup starts on its own.'
    )


def reaches_a_box(provider: str) -> bool:
    """Whether a server box can be handed a credential for `provider`. With Varic's LLM proxy
    on, only the vendors the proxy carries (`llm_tokens.PROXIED`) -- a box never holds a key
    then, the same rule a ticket run on that box follows. With it off, the key itself."""
    from django.conf import settings

    from . import llm_tokens

    return not settings.VARIC_BOX_LLM_PROXY or provider in llm_tokens.PROXIED


def for_a_box(work, project) -> dict:
    """The model fields and the ONE credential a box is handed for a setup run of `project`:
    a job token for the writer's vendor and the proxy's address, or -- with the proxy off --
    that vendor's own key. Never a second vendor's."""
    from django.conf import settings

    from . import llm_tokens
    from .credresolve import anthropic_key_for

    chosen = models_for(project)
    provider = chosen['provider']
    out = {'setup_model': chosen['model'], 'setup_stronger': chosen['stronger']}
    if is_server(provider):
        out['endpoint'] = endpoint_for(project, with_address=not settings.VARIC_BOX_LLM_PROXY)
    if settings.VARIC_BOX_LLM_PROXY:
        if provider in llm_tokens.PROXIED:
            out['llm_token'] = llm_tokens.mint(work, [provider])
            out['llm_base_urls'] = llm_tokens.base_urls()
        return out
    if provider == 'anthropic':
        out['anthropic_key'] = anthropic_key_for(project) or ''
    elif not is_server(provider):
        out['provider_keys'] = key_for(project, provider)
    return out
