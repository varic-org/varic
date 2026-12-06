"""THE provider registry: every AI provider varic connects, how each one connects, and where.

One entry per provider. Every provider list in the backend derives from `REGISTRY`, the app's
own copy is generated from it (`apps/frontend/src/providers/registry_gen.ts`), and the app asks
`GET /providers/` which of them a scope may connect:

    python3 infra/scripts/gen_providers.py          # after changing REGISTRY

A new provider is one entry here and nothing else. `hidden` keeps one out of every screen while
its plumbing stays (none today). `models_page` is where a person browses a gateway's models (the picker links it).
`live_models` marks a gateway: its models are typed and looked
up live at that fixed, public address (`provider_models.py`), never listed in the catalog.

How a provider connects (`methods`): an API key, a personal plan (a Claude subscription, a
ChatGPT sign-in) or a server the user runs. A personal plan is one person's: it is kept "Just me,
on this computer" or by a local project, never by the team and never by a cloud project.

Pure data at import -- no Django -- so the generator can load this file on its own.
"""

from __future__ import annotations

API_KEY, SUBSCRIPTION, CHATGPT, SERVER = 'api_key', 'subscription', 'chatgpt', 'server'
PERSONAL = frozenset({SUBSCRIPTION, CHATGPT})
#: Where a provider is connected: the hosted workspace (its team), the desktop app's workspace
#: (just me, on this computer), or one project.
TEAM, JUST_ME, PROJECT = 'team', 'just_me', 'project'
#: Whose key acts, where it is one person's: just me, on this computer.
MINE = 'mine'
#: A gateway's `decides.rank`: Automatic tries it after every vendor's own Decisions API.
LAST = 1000


def _key(placeholder, url, pattern, blurb):
    return {'kind': API_KEY, 'personal': False, 'label': 'API key', 'placeholder': placeholder,
            'url': url, 'pattern': pattern, 'blurb': blurb}  # fmt: skip


def _plan(kind, label, action, blurb):
    return {'kind': kind, 'personal': True, 'label': label, 'action': action, 'blurb': blurb}


REGISTRY: tuple[dict, ...] = (
    {
        'id': 'anthropic', 'label': 'Claude', 'vendor': 'Anthropic', 'long_label': 'Claude',
        'harness': 'claude', 'dot': 'type.fullstack.solid', 'integration': 'anthropic', 'proxy': 'anthropic', 'proxied': True, 'builtin': 'claude',
        'hidden': False, 'decides': None,
        'live_models': None, 'models_page': None,
        'methods': [
            _key('sk-ant-api03-…', 'https://console.anthropic.com/settings/keys',
                 r'^sk-ant-(?!oat)[0-9A-Za-z_-]{10,}$', 'Billed per use to your Anthropic account.'),
            _plan(SUBSCRIPTION, 'Claude subscription', 'Sign in with Claude',
                  'Uses your Claude plan’s limits. Opens your browser to sign in.'),
        ],
    },
    {
        'id': 'openai', 'label': 'OpenAI', 'vendor': 'OpenAI', 'long_label': 'OpenAI',
        'harness': 'codex', 'dot': 'type.backend.solid', 'integration': 'openai', 'proxy': 'openai/v1', 'proxied': True, 'builtin': 'codex',
        'hidden': False, 'decides': {'model': 'gpt-6-luna', 'name': 'gpt-6-luna', 'label': 'OpenAI decisions', 'rank': 1},
        'live_models': None, 'models_page': None,
        'methods': [
            _key('sk-proj-…', 'https://platform.openai.com/api-keys',
                 r'^sk-(?!ant-)[0-9A-Za-z_-]{16,}$', 'Billed per use to your OpenAI account.'),
            _plan(CHATGPT, 'ChatGPT sign-in', 'Sign in with ChatGPT',
                  'Uses your ChatGPT plan’s limits. You sign in with a short code in your browser.'),
        ],
    },
    {
        'id': 'google', 'label': 'Gemini', 'vendor': 'Google', 'long_label': 'Google Gemini',
        'harness': 'pi', 'dot': 'type.frontend.solid', 'integration': 'gemini', 'proxy': 'google/v1beta', 'proxied': True, 'builtin': 'gemini',
        'hidden': False, 'decides': None,
        'live_models': None, 'models_page': None,
        # Loose on purpose: Google issues more than one key format.
        'methods': [
            _key('AIza…', 'https://aistudio.google.com/apikey', r'^[0-9A-Za-z_.-]{20,}$',
                 'Google AI Studio keys are free to create.'),
        ],
    },
    {
        'id': 'openrouter', 'label': 'OpenRouter', 'vendor': 'OpenRouter', 'long_label': 'OpenRouter',
        'harness': 'pi', 'dot': 'type.gateway.solid', 'integration': None, 'proxy': 'openrouter/v1', 'proxied': True, 'builtin': None,
        'hidden': False, 'decides': {'model': 'jev', 'name': 'Jev 1.13', 'label': 'OpenRouter decisions', 'rank': LAST},
        'live_models': 'https://openrouter.ai/api/v1/models', 'models_page': 'https://openrouter.ai/models',
        'methods': [
            _key('sk-or-v1-…', 'https://openrouter.ai/settings/keys', r'^sk-or-[0-9A-Za-z_-]{8,}$',
                 'One key for models from many vendors, billed by OpenRouter.'),
        ],
    },
    {
        'id': 'endpoint', 'label': 'My model', 'vendor': 'My model', 'long_label': 'Your server',
        'harness': 'pi', 'dot': 'type.server.solid', 'integration': None, 'proxy': 'endpoint', 'proxied': True, 'builtin': None,
        'hidden': False, 'decides': None,
        'live_models': None, 'models_page': None,
        'methods': [{'kind': SERVER, 'personal': False, 'label': 'Your server',
                     'blurb': 'A model server you run. Your code and prompts go to it and nowhere else.'}],
    },
)  # fmt: skip

BY_ID = {p['id']: p for p in REGISTRY}


def ids() -> tuple[str, ...]:
    return tuple(BY_ID)


def visible() -> list[dict]:
    return [p for p in REGISTRY if not p['hidden']]


def label(provider: str) -> str:
    return BY_ID[provider]['label'] if provider in BY_ID else provider


def step_word(provider: str) -> str:
    """How the readiness checklist names a provider: Claude by its maker ("Anthropic", the key
    it asks for), the user's own server as "your server", every other by its long label."""
    if provider == 'endpoint':
        return 'your server'
    if provider not in BY_ID:
        return provider
    return BY_ID[provider]['vendor' if provider == 'anthropic' else 'long_label']


def keyed() -> tuple[str, ...]:
    """Every provider an API key connects."""
    return tuple(p['id'] for p in REGISTRY if any(m['kind'] == API_KEY for m in p['methods']))


def method(provider: str, kind: str) -> dict | None:
    return next((m for m in BY_ID[provider]['methods'] if m['kind'] == kind), None)


def deciders() -> tuple[dict, ...]:
    """The Decisions APIs a project can use, in the order Automatic tries them (`decide.py`):
    {'id': the stored decision model, 'provider', 'label': the API's name, 'model': its name}."""
    found = sorted((p for p in REGISTRY if p['decides']), key=lambda p: p['decides']['rank'])
    return tuple({'id': p['decides']['model'], 'provider': p['id'], 'label': p['decides']['label'],
                  'model': p['decides']['name']} for p in found)  # fmt: skip


def personal_here(project=None, local: bool | None = None) -> bool:
    """Whether a personal plan may be connected in this scope: never on hosted; on this
    computer the workspace (just me) and a project that runs here -- `local` for one not yet
    created."""
    from django.conf import settings

    from . import local_box

    if not settings.PERSONAL_LOGINS_STORE:
        return False
    if project is not None:
        return local_box.runs_here(project)
    return True if local is None else local


def acting_keys(project=None, workspace=None) -> dict[str, dict]:
    """{provider: {whose, tail, refused}} for every keyed provider: the key work in this scope
    WOULD spend (`credresolve.key_sources`), never the key. `whose`: 'project', 'mine' (just
    me, on this computer), 'team' or None for none; `tail` its recognisable ends, None for a
    team key spent through Varic on a pass and for a sign-in; `refused`: its vendor's last
    check of it said no (`provider_checks`)."""
    from django.conf import settings

    from credentials_core import vendor_keys

    from . import credresolve
    from .credresolve.facade import workspace_of
    from .models import WorkspaceCredential

    sources = credresolve.key_sources(project, workspace)
    held = credresolve.resolved_keys(project, workspace=workspace)
    shared = workspace_of(project, workspace)
    row = WorkspaceCredential.of(shared) if shared is not None else None
    checks = {
        credresolve.PROJECT: getattr(getattr(project, 'credential', None), 'provider_checks', {}),
        credresolve.WORKSPACE: row.provider_checks if row is not None else {},
    }
    whose = {
        credresolve.PROJECT: PROJECT,
        credresolve.WORKSPACE: MINE if settings.PERSONAL_LOGINS_STORE else TEAM,
        credresolve.TEAM: TEAM,
    }
    out = {}
    for provider in keyed():
        source = sources.get(provider)
        key, of = held.get(provider, ('', None))
        stored = of == source and source in checks  # a key kept here, not a pass or a sign-in
        out[provider] = {
            'whose': whose.get(source),
            'tail': vendor_keys.tail(key) if stored else None,
            'refused': stored and (checks[source].get(provider) or {}).get('ok') is False,
        }
    return out


def view(*, project=None, workspace=None, local: bool | None = None) -> dict:
    """The registry as one scope sees it: each visible provider, the methods it may connect
    with there, and -- for a project or a workspace -- whether any login of it acts there and
    (`key`) whose API key work there would spend. `team_workspace`: the hosted workspace whose
    team key this computer spends ({id, name}), None anywhere else -- the name a 'team' key is
    said with, which is not this computer's own record of the workspace."""
    from django.conf import settings

    from .credresolve import held_providers, team_workspace

    scoped = project is not None or workspace is not None or local is not None
    personal = personal_here(project, local) if scoped else True
    held = held_providers(project, workspace=workspace) if project or workspace else None
    keys = acting_keys(project, workspace) if held is not None else {}
    out = []
    for p in visible():
        row = {'id': p['id'], 'label': p['label'],
               'methods': [m['kind'] for m in p['methods'] if personal or not m['personal']]}  # fmt: skip
        if held is not None:
            row['connected'] = p['id'] in held
            if p['id'] in keys:
                row['key'] = keys[p['id']]
        out.append(row)
    if project is not None or local is not None:
        scope = PROJECT
    elif workspace is not None:
        scope = JUST_ME if settings.PERSONAL_LOGINS_STORE else TEAM
    else:
        scope = ''
    return {
        'scope': scope,
        'providers': out,
        'team_workspace': team_workspace() if scoped else None,
    }
