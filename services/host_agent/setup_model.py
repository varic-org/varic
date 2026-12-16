from __future__ import annotations

import shutil

from llm_core.runtime.scrub import NO_AI

_CLI = {'claude': 'claude', 'codex': 'codex'}
_NAMED = {'claude': 'Claude', 'codex': 'Codex'}
_VENDOR = {
    'anthropic': 'Claude',
    'openai': 'OpenAI',
    'google': 'Google Gemini',
    'openrouter': 'OpenRouter',
}

#: Setup was handed no model: nothing is chosen in its place.
NO_MODEL = NO_AI
NO_SERVER = (
    'This project builds on your own server and Varic was not handed its address. Check the '
    'server under Models, then try again.'
)


def _cli(name: str):
    """The CLI the app (or the box's installer) put on PATH. Never a copy bundled in an SDK's
    wheel, which the SDK prefers when not told which to run and which is not the pinned one."""
    return shutil.which(name)


class NotReady(RuntimeError):
    pass


def _endpoint(cred: dict, token: str, urls: dict) -> dict:
    """The server as the owned loop dials it: on a box, Varic's relay on the unit's job token
    (the server's key stays with Varic, R435); on this computer, the server itself."""
    conn = dict(cred.get('endpoint') or {})
    if token and urls.get('endpoint'):
        conn.update(base_url=urls['endpoint'], token=token)
    if not conn.get('base_url'):
        raise NotReady(NO_SERVER)
    return conn


def conversation_kwargs(cred: dict, home: str, *, where: str = 'this computer') -> dict:
    from llm_core.catalog import model_catalog_gen as catalog

    model = str(cred.get('setup_model') or '')
    if not model:
        raise NotReady(NO_MODEL)
    dialect = catalog.dialect_for(model)
    provider = catalog.provider_for(model) or ''
    vendor = _VENDOR.get(provider, provider)
    name = _CLI.get(dialect, '')
    cli = _cli(name) if name else None
    token = str(cred.get('llm_token') or '')
    urls = dict(cred.get('llm_base_urls') or {})
    out = {'model': model}
    if dialect == 'endpoint':
        return {**out, 'endpoint': _endpoint(cred, token, urls)}
    if dialect == 'claude':
        spends = {**out, 'oauth_token': _claude(cred, home, cli, token, urls)}
    elif provider == 'openai' and cred.get('codex_auth'):
        # A ChatGPT sign-in on this computer: codex's auth.json, and no key beside it.
        spends = {**out, 'codex_auth': str(cred['codex_auth'])}
    else:
        proxied = bool(token and urls.get(provider))
        key = token if proxied else str((cred.get('provider_keys') or {}).get(provider) or '')
        if not key:
            raise NotReady(
                f'This project builds with {vendor} and has no key saved for it. Add the key '
                'in Settings → AI providers, then try again.'
            )
        base = {provider: urls[provider]} if proxied else {}
        spends = {**out, 'provider_keys': {provider: key}, 'base_urls': base}
        window = cred.get('setup_window')
        if isinstance(window, int) and window > 0:
            # A gateway model's window, from its listing: the owned loop trims to it.
            spends['window'] = window
    if name and cli is None:
        raise NotReady(
            f'The {_NAMED[name]} CLI was not found on {where}, so setup cannot run. Reinstall '
            'Varic and try again.'
        )
    return spends


def _claude(cred: dict, home: str, cli, token: str, urls: dict):
    from llm_core.harnesses.claude.auth import ApiKey, SubscriptionToken

    if token and urls.get('anthropic'):
        return ApiKey(token, base_url=urls['anthropic'], config_dir=home, cli_path=cli)
    subscription = cred.get('auth_mode') == 'subscription'
    secret = str(cred.get('oauth_token' if subscription else 'anthropic_key') or '')
    if not secret and subscription:
        raise NotReady(
            'This project runs on a Claude subscription and none is connected. Connect '
            'Claude in the project, then try again.'
        )
    if not secret:
        raise NotReady(
            'This project runs on an Anthropic API key and none is saved. Add one in the '
            'project, then try again.'
        )
    kind = SubscriptionToken if subscription else ApiKey
    return kind(secret, config_dir=home, cli_path=cli)
