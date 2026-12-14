"""Web search from a member's desktop: AI Chat and Varic Agents on that computer search through
the Varic server's SearXNG, which never has a public port.

HOSTED HALF. `listing` rides the team pass (`team_pass.mint`): the route's address when this
server has search, {} when it has none. `search_here` serves the route (`boxlink/web_search.py`).

DESKTOP HALF. `TeamSearch` is the search callable `llm_core.web.Web` takes: each call is one
POST to the route with the pass. Every failure is a `SearchDown` sentence naming the remedy,
which the tool hands the model as one honest line.
"""

from __future__ import annotations

import requests
from django.conf import settings

from llm_core.web import Found, Hit, SearchDown, searx

SEARCH_PATH = '/llm/web/search'
NOT_HERE = 'Web search is not set up on this Varic server.'
#: Seconds one call waits for the Varic server: its own search deadline and a margin.
WAIT = searx.DEADLINE_S + 10


def listing() -> dict:
    """What the pass says of web search: where to ask, or {} when this server has none."""
    if not settings.VARIC_SEARXNG_URL:
        return {}
    return {'search_url': f'{settings.PUBLIC_APP_URL}{SEARCH_PATH}'}


def search_here(queries) -> dict:
    """One search, as the route answers it: `{results, unresponsive}`, or `{down}`."""
    try:
        found = searx.search(settings.VARIC_SEARXNG_URL, queries)
    except SearchDown as exc:
        return {'down': f'Web search did not answer: {exc.reason}.'}
    return {
        'results': [{'title': h.title, 'url': h.url, 'snippet': h.snippet} for h in found.hits],
        'unresponsive': list(found.unresponsive),
    }


# ── the desktop half ─────────────────────────────────────────────────────────


class TeamSearch:
    """`queries -> Found` through the Varic server. Holds the pass; nothing else."""

    def __init__(self, url, token, workspace, session=None):
        self.url, self.token, self.workspace = url, token, workspace
        self.session = session or requests.Session()

    def __call__(self, queries) -> Found:
        server = f'{self.workspace}’s Varic server'
        try:
            resp = self.session.post(
                self.url,
                json={'queries': list(queries)},
                headers={'Authorization': f'Bearer {self.token}'},
                timeout=WAIT,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise SearchDown(
                f'could not reach {server} ({type(exc).__name__}); this computer may be offline'
            ) from None
        said = _said(resp)
        status = resp.status_code
        if status == 200 and isinstance(said.get('results'), list):
            hits = tuple(
                Hit(str(r.get('title') or ''), str(r.get('url') or ''), str(r.get('snippet') or ''))
                for r in said['results']
                if isinstance(r, dict) and r.get('url')
            )
            return Found(hits, tuple(str(e) for e in said.get('unresponsive') or ()))
        if status == 401:
            raise SearchDown(f'{server} refused this computer’s team pass; sign in to it again')
        if status == 429:
            raise SearchDown(f'{server} is rate-limiting your searches; try again in a minute')
        if status == 503:
            raise SearchDown(f'web search is not set up on {server}')
        raise SearchDown(_words(said) or f'{server} could not search (HTTP {status})')


def _said(resp) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _words(said) -> str:
    error = said.get('error')
    message = error.get('message') if isinstance(error, dict) else ''
    return message.strip().rstrip('.') if isinstance(message, str) else ''
