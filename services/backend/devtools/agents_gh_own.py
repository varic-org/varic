"""Whether the reviewer GitHub says was asked is the account the agent acts as.

GitHub's report names the reviewer asked; who the agent's token is comes from GitHub with that
token (kept an hour). When either is unknown the answer is no: the run does not start.
"""

from __future__ import annotations

import hashlib
import logging

import requests
from django.core.cache import cache

from . import agents_github

log = logging.getLogger('varic.devtools')
KEEP_S = 3600
TIMEOUT_S = 8


def asked(agent, payload) -> bool:
    from . import execution

    reviewer = payload.get('requested_reviewer') if isinstance(payload, dict) else None
    login = str((reviewer or {}).get('login') or '').lower() if isinstance(reviewer, dict) else ''
    token = login and agents_github.token(execution.of_agent(agent))
    return bool(token) and _login(token) == login


def _login(token: str) -> str:
    """The account `token` acts as on GitHub, lowercased; '' when GitHub does not say."""
    key = 'agents-gh-login:' + hashlib.sha256(token.encode()).hexdigest()
    if (known := cache.get(key)) is not None:
        return known
    try:
        resp = requests.get('https://api.github.com/user', timeout=TIMEOUT_S,
                            headers=agents_github._headers(token))  # fmt: skip
        login = str(resp.json().get('login') or '').lower() if resp.status_code == 200 else ''
    except (requests.RequestException, ValueError) as exc:
        log.info('GitHub did not say who the token is: %s', type(exc).__name__)
        return ''
    if login:
        cache.set(key, login, KEEP_S)
    return login
