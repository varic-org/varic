"""Read one public web page as text: the one fetcher setup, AI Chat and Varic Agents share.

GET only, http(s) only, 15 seconds, 2 MB, text only (HTML reduced to its words). Every host is
resolved and EVERY answer screened with `setup_core.netguard.blocked` -- the backend URL guard's
blocklist -- and the connection is pinned to the address that was screened, so a DNS answer
that changes between the check and the connect (rebinding) reaches nothing. Each redirect hop is
a new URL, screened the same way.

Stdlib only. `ssl` is on test_oneway's allow-list for the pinned https connection.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from setup_core import netguard

TIMEOUT_S = 15.0
MAX_BYTES = 2 * 1024 * 1024
#: What the model is handed: the start of the page. 2 MB of text is not a tool result.
MAX_CHARS = 40_000
MAX_HOPS = 5

_UNSAFE = re.compile(r'[\x00-\x20\x7f]')
_TEXTUAL = re.compile(r'^(text/|application/(json|xml|xhtml\+xml|javascript|x-yaml|yaml))')


class Refused(ValueError):
    pass


@dataclass(frozen=True)
class Page:
    """What a read came to. `url` is the final one, after redirects."""

    url: str
    status: int
    text: str
    cut: bool
    error: str = ''
    refused: bool = False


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
        self.sock = self.held = socket.create_connection((self._ip, self.port), self.timeout)


class _Https(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self.held = self._context.wrap_socket(sock, server_hostname=self.host)


def _cut_off(conn) -> None:
    """The deadline: shut the socket so a read blocked on a server that drips its answer a
    byte at a time returns now. Each recv's own timeout restarts with every byte, so it alone
    would hold the worker for hours."""
    sock = getattr(conn, 'held', None)  # `conn.sock` is None once the response owns it
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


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


def _get(url: str, deadline: float, user_agent: str):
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
    timer = threading.Timer(max(0.0, deadline - time.monotonic()), _cut_off, (conn,))
    timer.daemon = True
    timer.start()
    try:
        path = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
        conn.request('GET', path, headers={'User-Agent': user_agent, 'Accept': 'text/*'})
        resp = conn.getresponse()
        body = bytearray()
        while len(body) <= MAX_BYTES and time.monotonic() < deadline:
            chunk = resp.read(65536)
            if not chunk:
                break
            body += chunk
        return resp.status, resp.headers, bytes(body)
    finally:
        timer.cancel()
        conn.close()


def fetch(url: str, *, max_chars: int = MAX_CHARS, user_agent: str = 'varic') -> Page:
    """The page as text, at most `max_chars` of it -- or why it was not read."""
    url = str(url or '').strip()
    deadline = time.monotonic() + TIMEOUT_S
    try:
        for _ in range(MAX_HOPS + 1):
            status, headers, body = _get(url, deadline, user_agent)
            if status in (301, 302, 303, 307, 308) and headers.get('Location'):
                to = urljoin(url, headers['Location'])
                if _UNSAFE.search(to):
                    # Never echoed: the page wrote it, and an error line is not inside the
                    # untrusted frame the page's own text goes in.
                    return Page(url, status, '', False, 'it redirected to an invalid address')
                url = to
                continue
            break
        else:
            return Page(url, 0, '', False, f'more than {MAX_HOPS} redirects')
    except Refused as exc:
        return Page(url, 0, '', False, str(exc), refused=True)
    except (OSError, http.client.HTTPException) as exc:
        return Page(url, 0, '', False, str(exc) or type(exc).__name__)
    ctype = (headers.get('Content-Type') or 'text/plain').lower()
    if not _TEXTUAL.match(ctype):
        return Page(url, status, '', False, f'not text ({ctype.split(";")[0]})')
    charset = re.search(r'charset=([\w-]+)', ctype)
    try:
        text = body[:MAX_BYTES].decode(charset.group(1) if charset else 'utf-8', 'replace')
    except LookupError:
        text = body[:MAX_BYTES].decode('utf-8', 'replace')
    if 'html' in ctype:
        text = html_text(text)
    # Past the deadline the body is whatever arrived in time: the page is longer than that.
    cut = len(text) > max_chars or len(body) > MAX_BYTES or time.monotonic() >= deadline
    return Page(url, status, text[:max_chars], cut)


def read_url(
    url: str, *, max_chars: int = MAX_CHARS, user_agent: str = 'varic'
) -> tuple[str, bool]:
    """The page as text for the model, or a refusal it can read. `(text, is_error)`."""
    page = fetch(url, max_chars=max_chars, user_agent=user_agent)
    if page.refused:
        return f'varic refused to read {page.url}: {page.error}.', True
    if page.error.startswith('more than'):
        return f'varic stopped reading {page.url}: {page.error}', True
    if page.error.startswith('not text'):
        return f'{page.url} is {page.error}; read_url only reads text.', True
    if page.error:
        return f'could not read {page.url}: {page.error}', True
    tail = '\n[...cut: the page is longer]' if page.cut else ''
    return f'HTTP {page.status} from {page.url}\n{page.text}{tail}', page.status >= 400
