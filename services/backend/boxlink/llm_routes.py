"""What `/llm/<vendor>/<path>` serves: the paths each vendor opens, the header its key goes
in, and the query parameters never forwarded. Anything not here is 404 at the proxy.

`root` is set only for a vendor `llm_core` has no base URL for; the rest go wherever
`vendor_route.target` sends them (a team's own server for `endpoint`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode


@dataclass(frozen=True)
class Route:
    paths: re.Pattern
    #: Headers the real key is written to: `authorization` is `Bearer <key>`.
    auth: tuple[str, ...]
    root: str = ''
    drop_query: tuple[str, ...] = ()
    #: Prepended upstream when the caller's base URL already ended in it and the path omits it.
    version: str = ''


ROUTES = {
    'anthropic': Route(re.compile(r'v1/messages(/count_tokens)?'), ('x-api-key',)),
    'openai': Route(re.compile(r'v1/(responses|chat/completions)'), ('authorization',)),
    # `llm_core` posts `<base>/v1beta/models/…`; pi and Google's SDKs take a base that ends in
    # `/v1beta` and post `<base>/models/…`. One base URL serves both.
    'google': Route(
        re.compile(
            r'(v1beta/)?models/[\w.\-]+:(generateContent|streamGenerateContent|countTokens)'
        ),
        ('x-goog-api-key',),
        drop_query=('key',),
        version='v1beta/',
    ),
    'openrouter': Route(
        re.compile(r'v1/chat/completions'), ('authorization',), root='https://openrouter.ai/api'
    ),
    # Each wire's own header, never both (`auth_headers`). `llm_core`
    # posts `<base>/v1/…`; pi's OpenAI SDK posts `<base>/chat/completions`.
    'endpoint': Route(
        re.compile(r'(v1/)?(messages|chat/completions)'),
        ('x-api-key', 'authorization'),
        version='v1/',
    ),
}

#: Every header a key can arrive or leave in: never forwarded as the caller sent it.
KEY_HEADERS = {'authorization', 'x-api-key', 'x-goog-api-key'}


def route(vendor: str, path: str) -> Route | None:
    found = ROUTES.get(vendor)
    return found if found is not None and found.paths.fullmatch(path) else None


def upstream_path(found: Route, path: str) -> str:
    return found.version + path.removeprefix(found.version) if found.version else path


def auth_headers(found: Route, key: str, path: str = '') -> dict:
    """The key in the vendor's header. A route that opens both wires names two, and the path
    picks one: a server may refuse a request that carries the key twice."""
    if not key:
        return {}
    names = found.auth
    if len(names) > 1:
        names = ('authorization',) if path.endswith('chat/completions') else ('x-api-key',)
    return {h: f'Bearer {key}' if h == 'authorization' else key for h in names}


def query(found: Route, raw: str) -> str:
    if not found.drop_query:
        return raw
    return urlencode([(k, v) for k, v in parse_qsl(raw, keep_blank_values=True)
                      if k not in found.drop_query])  # fmt: skip
