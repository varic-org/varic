"""Codex env/auth/failure helpers for the orchestrator's CodexRunner.

MIRRORED from services/runner/runtime/codex.py (the source of truth) — the
orchestrator and the runner are separate services that never import each other
(the same reason model_catalog_gen is generated into each service instead of
shared). Keep these four helpers byte-equivalent to their runtime_codex.py
originals when either side changes; drift here means the runner and the
orchestrator jail codex differently, which is a credential-isolation bug.
"""

import json
import os
import re

CODEX_ENV_PASSTHROUGH = (
    'PATH',
    'TMPDIR',
    'LANG',
    'LC_ALL',
    'SSL_CERT_FILE',
    'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS',
    'HTTP_PROXY',
    'HTTPS_PROXY',
    'NO_PROXY',
    'ALL_PROXY',
    'OPENAI_BASE_URL',
)

# codex features every turn switches off: a fresh CODEX_HOME otherwise git-clones the plugin
# marketplace in the background (the clone outlives the turn, seen on 0.156.1), and the model
# gets only the tools varic grants. agents_core and spawn read this; the runner keeps a copy.
CODEX_OFF = (
    'plugins',
    'remote_plugin',
    'apps',
    'browser_use',
    'computer_use',
    'in_app_browser',
    'tool_suggest',
    'skill_search',
    'multi_agent',
    'image_generation',
    'goals',
)

_NON_RETRYABLE = re.compile(
    r'\b40[123]\b|unauthoriz|forbidden|invalid[^.\n]{0,20}api key|'
    r'incorrect[^.\n]{0,20}api key|authentication[_ ]?(failed|error)|'
    r'missing bearer|missing api key|missing credentials|not logged in|'
    r'codex login|insufficient quota|exceeded your current quota|billing',
    re.IGNORECASE,
)


def codex_child_env(source: dict, jail: str) -> dict:
    env = {
        'HOME': jail,
        'CODEX_HOME': os.path.join(jail, 'codex-home'),
        'NO_COLOR': '1',
        'TERM': 'dumb',
    }
    for name in CODEX_ENV_PASSTHROUGH:
        if source.get(name) is not None:
            env[name] = source[name]
    return env


def prepare_codex_home(jail: str, openai_api_key: str = '', auth_json: str = '') -> str:
    """A fresh CODEX_HOME with the run's credential written as auth.json at
    0600; auth_json (the whole `codex login` blob) wins over openai_api_key."""
    codex_home = os.path.join(jail, 'codex-home')
    os.makedirs(codex_home, exist_ok=True)
    payload = None
    if auth_json and auth_json.strip():
        payload = auth_json
    elif openai_api_key:
        payload = json.dumps({'auth_mode': 'apikey', 'OPENAI_API_KEY': openai_api_key})
    if payload is not None:
        auth_path = os.path.join(codex_home, 'auth.json')
        fd = os.open(auth_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(payload)
    return codex_home


def codex_auth_after(jail: str) -> str:
    """auth.json AFTER a run, or '' — codex rewrites it in place on a ChatGPT
    token refresh; the caller persists it back so the refresh survives the
    throwaway home."""
    try:
        with open(os.path.join(jail, 'codex-home', 'auth.json')) as f:
            return f.read()
    except OSError:
        return ''


def classify_codex_failure(text: str) -> tuple:
    tail = (text or '').strip()[-300:]
    if _NON_RETRYABLE.search(text or ''):
        return 'auth', f'Codex rejected the credentials/quota: {tail}'
    return 'infra', f'Codex run failed: {tail}'
