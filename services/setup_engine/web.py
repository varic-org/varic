"""`read_url`: the setup agent reads a page the person pointed it at.

"The docs are at this URL", "follow this blog post" -- the person's words outrank the repo, so
the agent needs to read what they link. It runs HERE, in the agent's own process (the box's host
agent, or the laptop), never inside the cage, and never as a `curl` the classifier would have to
judge.

GET only, http(s) only, 15 seconds, 2 MB, text only (HTML reduced to its words). Every host is
resolved and EVERY answer screened with `setup_core.netguard.blocked` -- the backend URL guard's
blocklist -- and the connection is pinned to the address that was screened, so a DNS answer
that changes between the check and the connect (rebinding) reaches nothing. Each redirect hop is
a new URL, screened the same way.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from setup_core import netguard

TIMEOUT_S = 15.0
MAX_BYTES = 2 * 1024 * 1024
#: What the model is handed: the start of the page. 2 MB of text is not a tool result.
MAX_CHARS = 40_000
MAX_HOPS = 5

READ_URL_TOOL = {
    'name': 'read_url',
    'description': (
        'Read a public web page (docs, a README on the web, a blog post the person linked) as '
        'text. GET only; private and internal addresses are refused. Use it for every URL the '
        'person gives you -- not curl.'
    ),
    'input_schema': {
        'type': 'object',
        'properties': {'url': {'type': 'string'}},
        'required': ['url'],
    },
}

_TEXTUAL = re.compile(r'^(text/|application/(json|xml|xhtml\+xml|javascript|x-yaml|yaml))')


class Refused(ValueError):
    pass


def vetted(host: str) -> list:
    """Every address `host` resolves to, when none of them is internal. Raises `Refused`."""
    if host in netguard.METADATA_HOSTS:
        raise Refused(f'{host} is the cloud metadata service')
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise Refused(f'{host} does not resolve') from None
    out = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split('%', 1)[0])
        bad = netguard.blocked(ip)
        if bad is not None:
            raise Refused(f'{host} points at {bad}, a private or internal address')
        out.append(str(ip))
    if not out:
        raise Refused(f'{host} does not resolve')
    return out


class _Http(http.client.HTTPConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _Https(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _Text(HTMLParser):
    _SKIP = frozenset({'script', 'style', 'noscript', 'svg', 'template'})
    _BLOCK = frozenset({'p', 'div', 'br', 'li', 'tr', 'pre', 'section', 'article', 'title'})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):  # noqa: ARG002
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._BLOCK or re.fullmatch(r'h\d', tag):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag in self._BLOCK or re.fullmatch(r'h\d', tag):
            self.parts.append('\n')

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    lines = (re.sub(r'[ \t\r\f\v]+', ' ', ln).strip() for ln in ''.join(parser.parts).split('\n'))
    return '\n'.join(ln for ln in lines if ln)


def _get(url: str, deadline: float):
    """One hop: `(status, headers, body)` from a pinned connection."""
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https'):
        raise Refused('only http:// and https:// URLs can be read')
    if parts.username or parts.password:
        raise Refused('a URL with a user or password in it is not read')
    host = (parts.hostname or '').rstrip('.')
    if not host:
        raise Refused('the URL has no host')
    ip = vetted(host)[0]
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    conn = (_Https if parts.scheme == 'https' else _Http)(host, port, ip, TIMEOUT_S)
    try:
        path = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
        conn.request('GET', path, headers={'User-Agent': 'varic-setup', 'Accept': 'text/*'})
        resp = conn.getresponse()
        body = bytearray()
        while len(body) <= MAX_BYTES and time.monotonic() < deadline:
            chunk = resp.read(65536)
            if not chunk:
                break
            body += chunk
        return resp.status, resp.headers, bytes(body)
    finally:
        conn.close()


def read_url(url: str) -> tuple[str, bool]:
    """The page as text for the model, or a refusal it can read. `(text, is_error)`."""
    url = str(url or '').strip()
    deadline = time.monotonic() + TIMEOUT_S
    try:
        for _ in range(MAX_HOPS + 1):
            status, headers, body = _get(url, deadline)
            if status in (301, 302, 303, 307, 308) and headers.get('Location'):
                url = urljoin(url, headers['Location'])
                continue
            break
        else:
            return f'varic stopped reading {url}: more than {MAX_HOPS} redirects', True
    except Refused as exc:
        return f'varic refused to read {url}: {exc}.', True
    except (OSError, http.client.HTTPException) as exc:
        return f'could not read {url}: {exc}', True
    ctype = (headers.get('Content-Type') or 'text/plain').lower()
    if not _TEXTUAL.match(ctype):
        return f'{url} is not text ({ctype.split(";")[0]}); read_url only reads text.', True
    charset = re.search(r'charset=([\w-]+)', ctype)
    try:
        text = body[:MAX_BYTES].decode(charset.group(1) if charset else 'utf-8', 'replace')
    except LookupError:
        text = body[:MAX_BYTES].decode('utf-8', 'replace')
    if 'html' in ctype:
        text = html_text(text)
    cut = len(text) > MAX_CHARS or len(body) > MAX_BYTES
    head = f'HTTP {status} from {url}\n'
    return head + text[:MAX_CHARS] + (
        '\n[...cut: the page is longer]' if cut else ''
    ), status >= 400


def tool(args: dict, emit) -> tuple[str, bool]:
    """The `read_url` tool: the page as text, and its row in the thread."""
    url = str((args or {}).get('url') or '').strip()
    text, is_error = read_url(url)
    step = f'read {url}'[:80]
    if is_error and text.startswith('varic refused'):
        emit({'event': 'step_refused', 'id': step, 'argv': ['read_url', url], 'why': text})
    else:
        emit({'event': 'step_finished', 'id': step, 'state': 'failed' if is_error else 'ok'})
    return text, is_error
