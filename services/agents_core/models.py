import json
import re
from pathlib import Path

import httpx

TIMEOUT = 15
CHAT_PREFIXES = ('gpt-', 'o1', 'o3', 'o4', 'o5', 'codex-')
NOT_AGENT = ('audio', 'realtime', 'live', 'tts', 'transcribe', 'image', 'imagen', 'veo', 'embed',
             'search', 'moderation', 'instruct', 'chat-latest', 'gemma', 'aqa', 'deep-research',
             ':batch')  # fmt: skip
LEGACY = re.compile(r'^(gpt-3\.5|gpt-4(-|$)|chatgpt-|o1-mini)')
SNAPSHOT = re.compile(r'-(\d{4}-\d{2}-\d{2}|\d{4})$')
CURATED = json.loads(Path(__file__).with_name('curated_models.json').read_text(encoding='utf8'))
TIERS = {'frontier': 'best', 'best': 'best', 'mid': 'balanced', 'cheap': 'fast'}
FASTISH = re.compile(r'flash|mini|nano|haiku|lite|lightning|turbo|small', re.I)


def usable(model_id):
    lower = model_id.lower().rsplit('/', 1)[-1]
    return not (any(w in lower for w in NOT_AGENT) or LEGACY.match(lower) or SNAPSHOT.search(lower))


def curated(provider, models, catalog):
    """The short list the picker shows first ([{id, tier, fast?}]), limited to live models;
    search reaches the rest. `catalog`: varic's model catalog rows, for providers without a
    hand-picked list. Empty for a provider with no list (endpoints show all)."""
    live = {m['id'] for m in models}
    rows = CURATED.get(provider) or [
        {
            'id': m['id'],
            'tier': TIERS.get(m.get('tier'), 'balanced'),
            'fast': m.get('auxiliary', False),
        }
        for m in catalog
        if m['provider'] == provider and m.get('selectable')
    ]
    return [r for r in rows if r['id'] in live] if live else rows


# ChatGPT lists only the models this codex client version can run.
CODEX_CLIENT = '0.156.1'


def fetch(login):
    """[{id, name}] the login's provider serves; NotImplementedError for a subscription."""
    env, p = login.env, login.provider
    if login.base_url:  # a team pass lists from the catalog: it is never sent to the vendor
        raise NotImplementedError
    if p == 'openai' and 'auth.json' in login.files:
        tokens = json.loads(login.files['auth.json']).get('tokens') or {}
        headers = {'Authorization': f'Bearer {tokens.get("access_token", "")}',
                   'chatgpt-account-id': tokens.get('account_id', '')}  # fmt: skip
        url = f'https://chatgpt.com/backend-api/codex/models?client_version={CODEX_CLIENT}'
        rows = _get(url, headers=headers)['models']
        return [{'id': r['slug'], 'name': r.get('display_name') or r['slug']} for r in rows
                if r.get('visibility', 'list') == 'list']  # fmt: skip
    if p == 'openai' and 'OPENAI_API_KEY' in env:
        rows = _get('https://api.openai.com/v1/models', env['OPENAI_API_KEY'])['data']
        return _sorted([r for r in rows if r['id'].startswith(CHAT_PREFIXES)])
    if p == 'anthropic' and 'ANTHROPIC_API_KEY' in env:
        headers = {'x-api-key': env['ANTHROPIC_API_KEY'], 'anthropic-version': '2023-06-01'}
        rows = _get('https://api.anthropic.com/v1/models?limit=1000', headers=headers)['data']
        return [{'id': r['id'], 'name': r.get('display_name') or r['id']} for r in rows]
    if p == 'google':
        url = 'https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000'
        rows = _get(url, headers={'x-goog-api-key': env['GEMINI_API_KEY']})['models']
        return [
            {'id': r['name'].removeprefix('models/'), 'name': r.get('displayName') or r['name']}
            for r in rows
            if 'generateContent' in r.get('supportedGenerationMethods', [])
        ]
    if p == 'openrouter':
        rows = _get('https://openrouter.ai/api/v1/models')['data']
        return _sorted([r for r in rows if 'tools' in r.get('supported_parameters', [])
                        and r.get('architecture', {}).get('output_modalities', ['text']) == ['text']])  # fmt: skip
    if p == 'endpoint':
        entry = json.loads(login.files['models.json'])['providers']['endpoint']
        key = env['VARIC_ENDPOINT_KEY']
        if entry['api'] == 'anthropic-messages':
            # Its base carries no version (`urlguard.messages_base`): the listing is /v1/models.
            headers = {'x-api-key': key, 'Authorization': f'Bearer {key}'}
            return _sorted(_get(entry['baseUrl'] + '/v1/models', headers=headers)['data'])
        return _sorted(_get(entry['baseUrl'] + '/models', key)['data'])
    raise NotImplementedError


def _get(url, key='', headers=None):
    headers = headers or ({'Authorization': f'Bearer {key}'} if key else {})
    resp = httpx.get(url, headers=headers, timeout=TIMEOUT, follow_redirects=False)
    resp.raise_for_status()
    return resp.json()


def _sorted(rows):
    rows = sorted(rows, key=lambda r: r.get('created') or 0, reverse=True)
    return [{'id': r['id'], 'name': r.get('name') or r['id']} for r in rows]
