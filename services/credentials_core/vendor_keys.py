"""Model-vendor API keys a project may hold (Settings → AI providers): check one against its
vendor, and show it without revealing it. Shared by both planes.

A check is one unbilled listing call. What a failure says is fixed text plus the status
code — never the vendor's response body, which can echo the key back.
"""

import time

import httpx

from .registry import ANTHROPIC

TIMEOUT_S = 10
VENDORS = (ANTHROPIC, 'openai', 'google', 'openrouter')
NAMES = {
    ANTHROPIC: 'Anthropic',
    'openai': 'OpenAI',
    'google': 'Google',
    'openrouter': 'OpenRouter',
}


def _request(vendor, key):
    if vendor == ANTHROPIC:
        return 'https://api.anthropic.com/v1/models?limit=1', {
            'x-api-key': key,
            'anthropic-version': '2023-06-01',
        }
    if vendor == 'openai':
        return 'https://api.openai.com/v1/models', {'Authorization': f'Bearer {key}'}
    if vendor == 'google':
        return 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=1', {
            'x-goog-api-key': key
        }
    if vendor == 'openrouter':  # /models is public; /key is the one that needs the key
        return 'https://openrouter.ai/api/v1/key', {'Authorization': f'Bearer {key}'}
    raise ValueError(f'No key check for {vendor!r}.')


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def check(vendor, key):
    """Ask the vendor whether `key` works. Returns `{ok, at, error}` — the stamp the page
    shows as "Checked 2m ago · works" or "401 — key revoked"."""
    url, headers = _request(vendor, key)
    at = now()
    try:
        resp = httpx.get(url, headers=headers, timeout=TIMEOUT_S, follow_redirects=False)
    except httpx.HTTPError as exc:
        return {
            'ok': None,
            'at': at,
            'error': f'Could not reach {NAMES[vendor]} ({type(exc).__name__}).',
        }
    if resp.status_code == 200:
        return {'ok': True, 'at': at, 'error': ''}
    if resp.status_code in (401, 403):
        why = 'key revoked or wrong' if resp.status_code == 401 else 'key not allowed'
        return {'ok': False, 'at': at, 'error': f'{resp.status_code} — {why}'}
    if resp.status_code == 429:
        return {'ok': True, 'at': at, 'error': '429 — works, but rate limited right now'}
    return {'ok': None, 'at': at, 'error': f'{NAMES[vendor]} answered {resp.status_code}.'}


def tail(key):
    """`sk-ant-…a3f9`: the prefix a person recognises and the last four, nothing between."""
    key = str(key or '').strip()
    if len(key) < 12:
        return '…' if key else ''
    head = next(
        (p for p in ('sk-ant-', 'sk-or-', 'sk-proj-', 'sk-', 'AIza') if key.startswith(p)), ''
    )
    return f'{head}…{key[-4:]}'
