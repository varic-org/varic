"""Does an address point inside a machine's own network? Stdlib only, so every plane can share it.

The cloud cage runs everything the agent asks for, because it is thrown away. The one thing a
throwaway container can still reach that is not its own is the network it sits on: the box's
private LAN and, on a cloud VM, the link-local metadata service that hands out the VM's
credentials (`169.254.169.254`). An argument naming one of those is asked, not run -- and
the metadata service is never run at all.

This reads every spelling a URL parser accepts (octal, hex, short and integer IPv4, v4 inside
v6, wildcard-DNS names like `10.0.0.5.nip.io`), URLs buried inside inline code, and -- in the
cage -- what a URL's hostname resolves to. It is still best-effort: code the cage runs can
build an address at run time. The wall is the cage egress firewall
(`infra/scripts/varic_cage_egress.sh`); this is the first layer, not the only one.

`blocked` is the one blocklist for a RESOLVED address: the backend's URL guard
(`devtools/urlguard.py`) and `webread` (setup's `read_url`, chat's and agents' `web_fetch`)
both screen every DNS answer with it.
It is explicit networks, not `is_private`, because Python version drift on 100.64/10 makes the
property checks unreliable.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import threading

METADATA_HOSTS = frozenset(
    {
        'metadata',
        'metadata.google.internal',
        'metadata.goog',
        'instance-data',
        'instance-data.ec2.internal',
    }
)
LOOPBACK_NAMES = frozenset({'localhost', 'localhost.localdomain', 'ip6-localhost'})

_BLOCKED_V4 = tuple(
    ipaddress.ip_network(n)
    for n in (
        '0.0.0.0/8',
        '10.0.0.0/8',
        '100.64.0.0/10',  # CGNAT
        '127.0.0.0/8',
        '169.254.0.0/16',  # link-local incl. cloud metadata
        '172.16.0.0/12',
        '192.0.0.0/24',
        '192.168.0.0/16',
        '198.18.0.0/15',  # benchmarking
        '224.0.0.0/4',  # multicast
        '240.0.0.0/4',  # reserved
        '255.255.255.255/32',
    )
)
_BLOCKED_V6 = tuple(
    ipaddress.ip_network(n)
    for n in (
        '::/128',
        '::1/128',
        '100::/64',  # discard-only
        '2001::/32',  # Teredo: tunnels to a v4 the client names, so refused whole
        '2001:db8::/32',  # documentation
        '64:ff9b:1::/48',  # local-use NAT64: translates into the operator's own network
        'fc00::/7',
        'fe80::/10',
        'ff00::/8',
    )
)
#: Same-host spellings of a v4 (mapped, SIIT's `::ffff:0:a.b.c.d`, the deprecated compatible
#: `::a.b.c.d`): the EMBEDDED v4 is what is screened (a mapped public address passes).
V4_IN_V6 = tuple(ipaddress.ip_network(n) for n in ('::ffff:0:0/96', '::ffff:0:0:0/96', '::/96'))
_NAT64 = ipaddress.ip_network('64:ff9b::/96')
_6TO4_V6 = ipaddress.ip_network('2002::/16')  # 6to4 -- v4 in bits 16..48
#: v6 that reaches a v4 THROUGH a translator or tunnel (NAT64, local-use NAT64, 6to4, Teredo):
#: the packet leaves this network, so the operator's allowlist (`private_reach`) never opens one.
TRANSLATED_V6 = (
    _NAT64,
    ipaddress.ip_network('64:ff9b:1::/48'),
    _6TO4_V6,
    ipaddress.ip_network('2001::/32'),
)


def embedded_v4(ip):
    """The v4 a v6 address spells -- mapped, SIIT, compatible, NAT64 or 6to4 -- else None.
    Teredo's obfuscated client address is not unwrapped: it is refused whole."""
    if ip.version == 4:
        return None
    if ip in _NAT64 or any(ip in net for net in V4_IN_V6):
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in _6TO4_V6:
        return ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)
    return None


def blocked(ip):
    """The address that makes `ip` internal (itself, or the v4 it embeds), or None."""
    if isinstance(ip, ipaddress.IPv4Address):
        return ip if any(ip in net for net in _BLOCKED_V4) else None
    if any(ip in net for net in _BLOCKED_V6):
        return ip  # before the v4 embeddings: `::1` is loopback, not the v4 0.0.0.1
    inner = embedded_v4(ip)
    return None if inner is None else blocked(inner)


_IPISH = re.compile(r'^\[?[0-9a-fA-FxX:.]+\]?$')


def host_of(token: str) -> str:
    """The host a token names: a URL's, `user@host`'s, `host:port`'s, or the token itself."""
    t = str(token).strip()
    if '://' in t:
        t = t.split('://', 1)[1].split('/', 1)[0]
    t = t.rsplit('@', 1)[-1]
    if t.startswith('['):
        return t[1:].split(']', 1)[0]
    if t.count(':') == 1:
        t = t.split(':', 1)[0]
    return t.lower()


def _v4(host: str, *, integers: bool):
    """A host in any IPv4 spelling a URL parser accepts: each part decimal, octal (`0251`) or
    hex (`0xA9`), and fewer than four parts fill the last one (`169.254.43518`, `2852039166`).
    A bare token must have all four parts -- `3000` is a port and `18.2` a version."""
    parts = host.split('.')
    if not 1 <= len(parts) <= 4 or (not integers and len(parts) != 4):
        return None
    nums = []
    for p in parts:
        try:
            if p.lower().startswith('0x'):
                nums.append(int(p[2:] or '0', 16))
            elif len(p) > 1 and p.startswith('0'):
                nums.append(int(p, 8))
            else:
                nums.append(int(p, 10))
        except ValueError:
            return None
    *head, last = nums
    if any(n > 255 for n in head) or last >= 256 ** (5 - len(nums)):
        return None
    value = last
    for i, n in enumerate(head):
        value += n << (8 * (3 - i))
    return ipaddress.IPv4Address(value)


_QUAD = re.compile(r'(?:^|[.-])(\d{1,3})[.-](\d{1,3})[.-](\d{1,3})[.-](\d{1,3})(?=[.-])')
_HEX_LABEL = re.compile(r'(?:^|[.-])([0-9a-f]{8})\.(?:nip\.io|sslip\.io|xip\.io)$')


def _embedded(host: str):
    """The address a wildcard-DNS name spells out (`10.0.0.5.nip.io`, `ip-10-0-0-5.internal`,
    `a9fea9fe.nip.io`) -- those resolve to it by design, no lookup needed."""
    m = _QUAD.search(host)
    if m and all(int(g) <= 255 for g in m.groups()):
        return ipaddress.IPv4Address('.'.join(m.groups()))
    m = _HEX_LABEL.search(host)
    return ipaddress.IPv4Address(int(m.group(1), 16)) if m else None


def ip_of(host: str, *, integers: bool = False):
    """The address a host literally is, or None. `integers` also reads the short, decimal, octal
    and hex forms a URL parser accepts (`http://2852039166/` is 169.254.169.254) -- only for a
    URL's host, since a bare `3000` is a port, not an address."""
    h = (host or '').strip('[]')
    if not h or not _IPISH.match(h):
        return None
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        return _v4(h, integers=integers)


def resolve(host: str, timeout: float = 2.0) -> list:
    """What DNS says `host` is, as address strings; [] when it cannot say within `timeout`."""
    out: list = []

    def lookup():
        try:
            out.extend({i[4][0] for i in socket.getaddrinfo(host, None)})
        except (OSError, UnicodeError):
            pass

    t = threading.Thread(target=lookup, daemon=True)
    t.start()
    t.join(timeout)
    return list(out)


def is_loopback(host: str) -> bool:
    if host in LOOPBACK_NAMES:
        return True
    ip = ip_of(host)
    return ip is not None and (ip.is_loopback or ip.is_unspecified)


#: The cloud providers' instance-credential services, by address.
METADATA_IPS = frozenset(
    ipaddress.ip_address(a)
    for a in ('169.254.169.254', '169.254.170.2', '100.100.100.200', 'fd00:ec2::254')
)


#: R797: the operator's private-network allowlist, as `ip -> bool`. setup_core imports nothing
#: outside the stdlib, so the process that read the list (`host_agent`, from
#: `credentials_core.private_reach`) hands its predicate in; until then nothing is allowed.
#: `blocked` never asks it: `webread` and the backend's URL guard stay strict.
_allowed = None


def allow_private(predicate) -> None:
    global _allowed
    _allowed = predicate


def _kind(ip) -> str:
    if ip in METADATA_IPS:
        return 'metadata'
    inner = blocked(ip)
    if inner is None or inner.is_loopback or inner.is_unspecified:
        return ''
    if inner in METADATA_IPS:
        return 'metadata'
    if _allowed is not None and _allowed(str(ip)):  # the spelling dialled: NAT64 is not its v4
        return ''
    return 'link-local' if inner.is_link_local else 'private'


def internal(host: str, *, integers: bool = False, lookup: bool = False) -> str:
    """'' when the host is public, a machine's own loopback, or not an address at all; else
    what it is: 'metadata', 'link-local' or 'private'. `lookup` also asks DNS about a name."""
    if host in METADATA_HOSTS:
        return 'metadata'
    ip = ip_of(host, integers=integers) or _embedded(host)
    if ip is not None:
        return _kind(ip)
    if not lookup or '.' not in host or not _NAME.match(host):
        return ''
    kinds = {_kind(ipaddress.ip_address(a.split('%')[0])) for a in resolve(host)}
    for k in ('metadata', 'link-local', 'private'):
        if k in kinds:
            return k
    return ''


_NAME = re.compile(r'^[a-z0-9.-]+$')
_URL = re.compile(r'[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\'"`<>()]+')


def reaches_internal(token: str, *, lookup: bool = False) -> tuple[str, str]:
    """`(host, kind)` when an argument points inside the machine's network, else ('', '').
    A URL anywhere inside the token counts (`fetch('http://10.0.0.5')` handed to `node -e`),
    and `lookup` resolves a URL's hostname."""
    t = str(token)
    for url in _URL.findall(t):
        host = host_of(url)
        kind = internal(host, integers=True, lookup=lookup)
        if kind:
            return host, kind
    host = host_of(t)
    kind = internal(host, integers='://' in t)
    return (host, kind) if kind else ('', '')
