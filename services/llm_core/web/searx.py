"""Ask a SearXNG instance: 1–3 queries, one merged, de-duplicated list of hits.

SearXNG is the one search backend (no paid service, no key): it runs beside the Varic server,
never on a public port, and answers JSON at `/search?format=json` when its settings allow it.
Queries run one after another under one overall deadline; the lists are merged round-robin by
rank, so every query's best answer leads, and a URL that two queries found shows once.

httpx is imported lazily: importing llm_core must not drag in an HTTP client.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

#: Every query together. A sync worker waits on this, so it is short.
DEADLINE_S = 15.0
TITLE_CHARS = 200
SNIPPET_CHARS = 300


@dataclass(frozen=True)
class Hit:
    title: str
    url: str
    snippet: str


@dataclass(frozen=True)
class Found:
    hits: tuple
    unresponsive: tuple = ()


class SearchDown(Exception):
    """Search could not answer. `reason` is a sentence the model and the person can read."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def canonical(url: str) -> str:
    """The URL two results are the same page under: host lowercased, no fragment, no
    trailing slash, no `utm_*` tracking."""
    parts = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.startswith('utm_')])
    path = parts.path.rstrip('/')
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ''))


def _clip(text, limit: int) -> str:
    one = ' '.join(str(text or '').split())
    return one[:limit] + ('…' if len(one) > limit else '')


def _one(client, base_url: str, query: str, timeout: float) -> dict:
    import httpx

    try:
        resp = client.get(
            f'{base_url}/search',
            params={'q': query, 'format': 'json', 'safesearch': '1'},
            timeout=timeout,
        )
    except httpx.TimeoutException:
        raise SearchDown('the search service did not answer in time') from None
    except httpx.HTTPError as exc:
        raise SearchDown(
            f'the search service could not be reached ({type(exc).__name__})'
        ) from None
    if resp.status_code == 403:
        raise SearchDown('the search service refused: JSON output is off in its settings')
    if resp.status_code != 200:
        raise SearchDown(f'the search service answered HTTP {resp.status_code}')
    try:
        got = resp.json()
    except ValueError:
        raise SearchDown('the search service answered something that is not JSON') from None
    return got if isinstance(got, dict) else {}


def _merge(lists: list, most: int) -> list:
    out, seen = [], set()
    for rank in range(max((len(rows) for rows in lists), default=0)):
        for rows in lists:
            if rank >= len(rows):
                continue
            row = rows[rank]
            key = canonical(row.url)
            if key in seen:
                continue
            seen.add(key)
            out.append(row)
            if len(out) >= most:
                return out
    return out


def search(
    base_url: str,
    queries,
    *,
    timeout: float = 8.0,
    per_query: int = 8,
    most: int = 20,
    transport=None,
) -> Found:
    """The merged hits for `queries`. Raises `SearchDown` when nothing could be asked."""
    import httpx

    deadline = time.monotonic() + DEADLINE_S
    lists, unresponsive = [], []
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        for query in queries:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                got = _one(client, base_url.rstrip('/'), query, min(timeout, left))
            except SearchDown:
                if lists:
                    break
                raise
            rows = []
            for row in got.get('results') or []:
                url = str((row or {}).get('url') or '')
                # `http:///go/…` (an engine's own redirect, no host) is nothing to read.
                if url.startswith(('http://', 'https://')) and urlsplit(url).hostname:
                    rows.append(
                        Hit(
                            _clip(row.get('title'), TITLE_CHARS),
                            url,
                            _clip(row.get('content'), SNIPPET_CHARS),
                        )
                    )
            lists.append(rows[:per_query])
            for engine in got.get('unresponsive_engines') or []:
                name = str(engine[0] if isinstance(engine, list | tuple) else engine)
                if name and name not in unresponsive:
                    unresponsive.append(name)
    return Found(tuple(_merge(lists, most)), tuple(unresponsive))
