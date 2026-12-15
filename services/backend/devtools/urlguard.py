"""SSRF guard for live-URL twin extraction.

The preview worker fetches customer-supplied URLs, so every fetch target is
screened: http/https only, no userinfo, DNS-resolve ALL A/AAAA answers and
reject when ANY resolved address is private/loopback/link-local/CGNAT/
multicast/reserved/metadata (IPv4 + IPv6, including v4-mapped `::ffff:…` and
NAT64 `64:ff9b::…` embeddings). Callers: project-Settings save (resolve=False,
syntactic + literal-IP only — the target needn't be up to save Settings), the
extract/refresh endpoints at enqueue, the celery task at run start, the
capture browser per redirect hop / subresource request (`check_host`), and the
capture launch, which pins Chromium's resolver to a vetted origin answer
(`resolve_and_screen` — the DNS-rebinding fix for §15.10 S1).

The blocklist is EXPLICIT networks, not `is_private` — Python version drift on
100.64/10 makes the property checks unreliable. Ports are deliberately
unrestricted (staging lives on odd ports). Every message is honest user-facing
copy: they land in SSE error frames and HTTP 400 details.

Pure stdlib plus `setup_core.netguard` (a stdlib leaf holding the blocklist) — no Django, no
network beyond getaddrinfo.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

from credentials_core import private_reach
from setup_core import netguard

#: `UrlGuardError.reason` for an address inside a private or internal network (the strict
#: screen); an allowlist-aware screen gives `private_reach`'s code instead.
INTERNAL = 'internal'


class UrlGuardError(ValueError):
    """Rejected URL/host — the message is user-facing copy, `reason` what a caller branches on."""

    def __init__(self, message, reason=''):
        super().__init__(message)
        self.reason = reason


# Names that resolve somewhere DIFFERENT for every person who types them. RFC 6761/6762
# special-use names plus the conventional intranet suffixes. A literal private IP is
# already refused by `validate_url` (it screens literal addresses even with
# resolve=False); these are the hole beside it, because `localhost` is a NAME and no
# lookup happens, so `http://localhost:3000` sails through the SSRF guard untouched.
#
# Lives HERE, not in api_extension_origins, because it is the one source of truth for
# "is this origin private" — ProjectSiteOrigin.save() computes `is_private` from it and
# the per-scope uniqueness constraint reads that flag, so a second copy that drifted
# would split one origin between the public and private uniqueness regimes.
PRIVATE_SUFFIXES = (
    '.localhost',
    '.local',
    '.internal',
    '.test',
    '.example',
    '.invalid',
    '.localdomain',
    '.home.arpa',
)


def is_private_host(host: str) -> bool:
    """True for names that are not globally unique — loopback, mDNS, intranet, or a
    single label with no dot (which resolves through the box's own search domain)."""
    host = (host or '').lower()
    if host == 'localhost' or host.endswith(PRIVATE_SUFFIXES):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # A bare label ('http://dev', 'http://staging') is resolved by the local search
        # domain, so it names a different machine on every network it is typed on.
        return '.' not in host
    return False  # a literal IP: validate_url screens the private ranges itself


def _screen_ip(ip, host='', allowlist=False) -> None:
    """The one blocklist (`setup_core.netguard`, shared with the setup agent's `read_url`), both
    callers. Raises UrlGuardError on a blocked address. `allowlist`: the operator's private
    allowlist (R797) is asked first -- a source's sign-in, never an origin claim."""
    bad = netguard.blocked(ip)
    if bad is None:
        return
    if allowlist:
        code = private_reach.current().refused(str(ip))
        if code is None:
            return
        raise UrlGuardError(private_reach.refusal(code, host), reason=code)
    raise UrlGuardError(
        f'{bad} points at a private or internal network — I can only read public sites.',
        reason=INTERNAL,
    )


def canonical_host(hostname: str) -> str:
    """The ONE canonical hostname form used for BOTH the SSRF screen and the
    browser's `--host-resolver-rules` pin. Strips whitespace/brackets, drops a
    trailing FQDN dot, and IDNA-encodes non-ascii labels to punycode. Chromium
    resolves the punycode/dot-normalized form, so the MAP rule token must be
    built from THIS — not the raw unicode host — or the pin silently no-ops for
    IDN / trailing-dot origins (§15.10 M3). Literal IPs pass through unchanged."""
    hostname = (hostname or '').strip().strip('[]')
    if not hostname:
        raise UrlGuardError('That URL is missing a hostname.')
    if hostname.endswith('.'):
        hostname = hostname[:-1]
    try:
        ipaddress.ip_address(hostname)
        return hostname  # literal — no IDNA
    except ValueError:
        pass
    if any(ord(char) > 127 for char in hostname):
        try:
            return hostname.encode('idna').decode('ascii')
        except UnicodeError:
            raise UrlGuardError(f"I couldn't make sense of the hostname {hostname!r}.")
    return hostname


def resolve_and_screen(hostname: str, *, allowlist: bool = False) -> list[str]:
    """Resolve ALL DNS answers, screen each, and RETURN the vetted IP strings in
    resolver order. Capture-side DNS-rebinding pin
    (S1): the caller pins the browser's resolver to a returned IP so the
    address that was screened is the address fetched. A literal IP is screened
    without DNS. ANY blocked answer rejects the host. Resolves the SAME canonical
    host the pin uses (`canonical_host`)."""
    host = canonical_host(hostname)  # raises on empty; punycode/dot-normalized
    # Literal fast path. UrlGuardError subclasses ValueError, so _screen_ip must
    # run OUTSIDE the parse's try/except or the rejection would be swallowed.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        _screen_ip(literal, host, allowlist)
        return [str(literal)]
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise UrlGuardError(
            f"I couldn't resolve {host} — check the URL and that the site is publicly reachable."
        )
    vetted = []
    for info in infos:
        address = info[4][0].split('%', 1)[0]  # strip any v6 zone id
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        _screen_ip(ip, host, allowlist)
        vetted.append(str(ip))
    if not vetted:
        raise UrlGuardError(
            f"I couldn't resolve {host} — check the URL and that the site is publicly reachable."
        )
    return vetted


def check_host(hostname: str) -> None:
    """DNS-resolve + screen EVERY answer (per redirect hop / subresource request).
    A literal IP is screened without DNS. ANY blocked answer rejects the host."""
    resolve_and_screen(hostname)


def validate_url(url: str, *, resolve: bool = True) -> None:
    """Full guard for a customer-supplied URL. resolve=False = syntactic +
    literal-IP screening only (Settings save — no DNS; the resolving guard
    runs at every fetch anyway)."""
    url = (url or '').strip()
    if len(url) > 500:  # matches DevToolsTwinExtraction.url / Project.preview_url max_length
        raise UrlGuardError('That URL is too long — preview URLs are capped at 500 characters.')
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 — accessing .port raises ValueError on a malformed port
    except ValueError:
        raise UrlGuardError("That doesn't look like a valid URL.")
    if parts.scheme not in ('http', 'https'):
        raise UrlGuardError('Only http:// and https:// URLs are supported.')
    if parts.username or parts.password:
        raise UrlGuardError("URLs with embedded credentials (user:pass@) aren't supported.")
    if not parts.hostname:
        raise UrlGuardError('That URL is missing a hostname.')
    if resolve:
        check_host(parts.hostname)
    else:
        try:
            literal = ipaddress.ip_address(parts.hostname)
        except ValueError:
            return
        _screen_ip(literal)
