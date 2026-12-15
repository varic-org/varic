"""Which private addresses this server may reach: the operator's allowlist (R797).

`VARIC_PRIVATE_ALLOW`, set in a server's own config (`.env.prod` on the app server,
`/etc/varic-host/host.env` on a worker) and never from the app, is the one exception to every
cloud-plane private-address refusal: IPv4/IPv6 CIDRs or addresses, comma or space separated.
A host name is not an entry -- a name is judged by what it resolves to.

Never allowable, whatever the list says: `STATIC_NEVER` (the setup cage's firewall drops the
same IPv4 set, tested equal), IPv6 that reaches a v4 through a translator or tunnel
(`netguard.TRANSLATED_V6`), what `discover` finds on this machine, and on the app server its
host's own addresses, which a container cannot see (`VARIC_HOST_NEVER`). An entry wholly inside
that set is a startup error; one containing part of it is kept with that part carved out.

Screens ask `current().refused(ip)` before their own blocklist: None for an allowed address,
else the code the refusal copy is keyed on. Unset = the empty policy, which allows nothing.

Run from services/:
    python -m unittest credentials_core.tests.test_private_reach -v
"""

import hashlib
import ipaddress
import logging
import os
import re
import socket
import sys

from setup_core import netguard

ENV = 'VARIC_PRIVATE_ALLOW'
#: The public address this server connects out from, for Settings › About (R797 item 9).
PUBLIC_IP_ENV = 'VARIC_PUBLIC_IP'
#: The app server's host addresses and docker networks, which its containers cannot see: written
#: by the host's `varic` CLI on every start (infra/scripts/selfhost/lib.sh `host_never_write`).
HOST_ENV = 'VARIC_HOST_NEVER'

log = logging.getLogger(__name__)

_net = ipaddress.ip_network


def _nets(text):
    return tuple(map(_net, text.split()))


#: Loopback, link-local (169.254.169.254), multicast, broadcast, Tailscale's DNS and Alibaba
#: Cloud's metadata inside 100.64/10, and AWS's IPv6 metadata service.
STATIC_NEVER = _nets(
    '0.0.0.0/8 127.0.0.0/8 169.254.0.0/16 224.0.0.0/4 255.255.255.255/32 100.100.100.100/32 '
    '100.100.100.200/32 ::/128 ::1/128 fe80::/10 ff00::/8 fd00:ec2::254/128'
)
#: What every STRICT IPv4 guard drops: the agent sandbox's relay (`agents_core/sandbox.py`),
#: which ignores the allowlist on purpose (R797 must-pass 7).
STRICT_V4 = _nets(
    '0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16'
)

#: IPv6 that only ever spells an IPv4: an entry inside one can never match (the v4 is judged).
_V4_SPELLINGS = (*netguard.TRANSLATED_V6, *netguard.V4_IN_V6)

NOT_LISTED = 'private_not_listed'
NO_LIST = 'private_no_list'
NEVER = 'never_allowed'
#: Not a refusal: what a form says under an accepted plain-http address (R797 item 5).
PLAIN_HTTP = 'plain_http'

#: R6: fixed sentences plus the host, never the URL (it can carry a secret). The UI frames " — ".
COPY = {
    NOT_LISTED: (
        "{host} is on a private network this server isn't allowed to reach — ask whoever runs "
        'this server to add it to the allowlist.'
    ),
    NO_LIST: (
        "{host} is on a private network this server isn't set up to reach — use a public https "
        'address, ask whoever runs this server, or run this project on your own machine.'
    ),
    NEVER: (
        "{host} is this server's own or a reserved address — Varic never connects there, even "
        "if it's on the allowlist."
    ),
    PLAIN_HTTP: "Plain http: traffic to {host} isn't encrypted inside your network.",
}
_SAFE_HOST = re.compile(r'[A-Za-z0-9.:-]+')
_LIMIT = 200


def refusal(code, host):
    """The sentence for `code`, naming `host` when it is plainly a host and short enough."""
    template = COPY[code]
    room = _LIMIT - len(template.replace('{host}', ''))
    host = str(host or '')
    if not _SAFE_HOST.fullmatch(host) or len(host) > room:
        host = 'That address'
    return template.format(host=host)


class BadEntry(ValueError):
    """A list that must stop the server from starting; `str()` names the entry."""


def _ip(raw):
    try:
        return ipaddress.ip_address(str(raw).split('%')[0])
    except ValueError:
        return None


def parse(raw):
    """The operator's entries as networks, in order, duplicates dropped. Raises `BadEntry`."""
    nets = []
    for entry in re.split(r'[\s,]+', (raw or '').strip()):
        if not entry:
            continue
        try:
            net = _net(entry)
        except ValueError:
            try:
                loose = _net(entry, strict=False)
            except ValueError:
                if re.fullmatch(r'[A-Za-z0-9.-]*[A-Za-z][A-Za-z0-9.-]*', entry):
                    raise BadEntry(
                        f'{ENV}: {entry!r} is a host name. List addresses or CIDRs; a name is '
                        'judged by what it resolves to.'
                    ) from None
                raise BadEntry(f'{ENV}: {entry!r} is not an IP address or CIDR.') from None
            raise BadEntry(f'{ENV}: {entry!r} has host bits set; write {loose} instead.') from None
        if net.version == 6 and any(net.subnet_of(n) for n in _V4_SPELLINGS):
            raise BadEntry(
                f'{ENV}: {entry!r} is IPv4 written as IPv6 (mapped, NAT64, 6to4 or Teredo) and '
                'can never match. List the IPv4 address or range itself.'
            )
        if net not in nets:
            nets.append(net)
    return nets


def public_ip(raw):
    """`VARIC_PUBLIC_IP` as text, '' when unset. Raises `BadEntry` unless it is public."""
    raw = (raw or '').strip()
    if not raw:
        return ''
    try:
        ip = ipaddress.ip_address(raw)  # no `%scope`, no spaces
    except ValueError:
        ip = None
    # A v4 written as v6 (mapped, NAT64, 6to4…) is judged by nothing here: write the v4 itself.
    if ip is None or not ip.is_global or any(ip in n for n in _V4_SPELLINGS):
        raise BadEntry(
            f'{PUBLIC_IP_ENV}: {raw!r} is not a public IP address. Use the address the internet '
            'sees for this server, written plainly; private, reserved and documentation ranges '
            '(such as 203.0.113.0/24) are not public.'
        )
    return str(ip)  # the shortest spelling, whatever was typed


class Policy:
    """The operator's entries, each with what was carved out of it, and the never set."""

    def __init__(self, entries=(), never=STATIC_NEVER):
        self.entries = tuple(entries)  # ((network, (carved, ...)), ...)
        self.never = tuple(never)

    @property
    def set(self):
        return bool(self.entries)

    @property
    def digest(self):
        """The list's fingerprint, the same on every server that has the same list ('' for
        none). Only the entries count: each server carves out its own addresses (R824)."""
        if not self.entries:
            return ''
        text = ','.join(sorted(str(net) for net, _ in self.entries))
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def describe(self):
        """The entries as Settings › About shows them, each with what was carved out of it."""
        return [{'cidr': str(net), 'except': [str(c) for c in cut]} for net, cut in self.entries]

    def refused(self, raw):
        """None when `raw` may be dialled, else the code of the refusal. Asked only about an
        address the caller's own screen already judged internal."""
        ip = _ip(raw)
        if ip is not None:
            if any(ip in n for n in netguard.TRANSLATED_V6):
                return NEVER  # leaves this network through a translator: never "inside" it
            ip = netguard.embedded_v4(ip) or ip
            if any(ip in n for n in self.never):
                return NEVER
            if any(ip in net for net, _ in self.entries):
                return None
        return NOT_LISTED if self.set else NO_LIST


EMPTY = Policy()


def _host_never(raw):
    """`VARIC_HOST_NEVER`'s networks. An entry that is not one is skipped and logged: it can
    only ever have narrowed the list."""
    out = []
    for entry in re.split(r'[\s,]+', (raw or '').strip()):
        try:
            out.append(_net(entry, strict=False))
        except ValueError:
            if entry:
                log.warning('%s: %r is not an address or range, skipped', HOST_ENV, entry)
    return out


def load(raw, discovered=None, hosts=(), host_never=None):
    """The policy for a list. `discovered` defaults to what `discover(hosts)` finds on this
    machine, and is only looked for when the list is set; `host_never` (default: this process's
    `VARIC_HOST_NEVER`) is added to it. Raises `BadEntry`."""
    nets = parse(raw)
    if not nets:
        return EMPTY
    if host_never is None:
        host_never = os.environ.get(HOST_ENV, '')
    never = list(STATIC_NEVER)
    found = discover(hosts) if discovered is None else discovered
    for net in [*found, *_host_never(host_never)]:
        net = _net(net, strict=False)
        if net not in never:
            never.append(net)
    entries = []
    for net in nets:
        same = [n for n in never if n.version == net.version]
        inside = next((n for n in same if net.subnet_of(n)), None)
        if inside is not None:
            raise BadEntry(
                f'{ENV}: {str(net)!r} is inside {inside}, which Varic never connects to '
                "(this server's own or a reserved address)."
            )
        entries.append((net, tuple(n for n in same if n.subnet_of(net))))
    return Policy(entries, never)


_installed = None
_logged = set()


def install(policy):
    """Make `policy` this process's answer; returns the one it replaced. Each carve-out is
    logged once per process."""
    global _installed
    previous, _installed = _installed, policy
    for line in (f'{n} allowed except {", ".join(map(str, c))}' for n, c in policy.entries if c):
        if line not in _logged:
            _logged.add(line)
            log.warning('%s: %s', ENV, line)
    return previous


def current():
    """This process's policy: the installed one, else the list in its environment."""
    if _installed is None:
        try:
            install(load(os.environ.get(ENV, '')))
        except BadEntry as exc:  # a process that never validated at startup: fail closed
            log.error('%s ignored, nothing private is allowed: %s', ENV, exc)
            install(EMPTY)
    return _installed


def plain_http_ok(addresses):
    """Whether plain http may carry a request to these (already resolved, about to be dialled)
    addresses: only when every one is allowed and none is public -- a public address, even a
    listed one, would carry it across the internet."""
    policy = current()
    ips = [_ip(a) for a in addresses]
    return bool(ips) and all(
        ip is not None and not ip.is_global and policy.refused(ip) is None for ip in ips
    )


def main(env=os.environ):
    """`python -m credentials_core.private_reach`, run in the backend image by the host's
    `varic` CLI before it replaces a running stack: the list as the server would load it, and
    on a bad entry (or a `VARIC_PUBLIC_IP` that is not public) that entry and why on one line,
    exit 1."""
    try:
        public_ip(env.get(PUBLIC_IP_ENV, ''))
        load(env.get(ENV, ''), hosts=(env.get('POSTGRES_HOST', ''), env.get('REDIS_HOST', '')))
    except BadEntry as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


# ── discovery: what this machine is, read from /proc (Linux; nothing elsewhere) ──────────


def _lines(path):
    try:
        with open(path) as fh:
            return fh.read().splitlines()
    except OSError:
        return []


def _hex4(word):
    return ipaddress.IPv4Address(int.from_bytes(bytes.fromhex(word), 'little'))


def _routes(path='/proc/net/route'):
    """`(interface, network)` per directly connected IPv4 route, plus the default gateway /32."""
    out = []
    for f in (line.split() for line in _lines(path)[1:]):
        if len(f) < 8 or (f[1] == '00000000') == (f[2] == '00000000'):
            continue
        net = f'{_hex4(f[2])}/32' if f[1] == '00000000' else f'{_hex4(f[1])}/{_hex4(f[7])}'
        out.append((f[0], _net(net, strict=False)))
    return out


def _local_v4(path='/proc/net/fib_trie'):
    out, last = set(), None
    for s in (line.strip() for line in _lines(path)):
        if s.startswith('|--'):
            last = s[3:].strip()
        elif s == '/32 host LOCAL' and last:
            out.add(_net(f'{last}/32'))
    return out


def _local_v6(path='/proc/net/if_inet6'):
    hexes = (line.split()[0] for line in _lines(path) if line.strip())
    return {_net(':'.join(h[i : i + 4] for i in range(0, 32, 4))) for h in hexes}


def discover(hosts=()):
    """This machine's own addresses, its docker networks (inside a container: every network it
    is on and its default gateway, the host's bridge address), and the addresses `hosts`
    resolve to -- never the LAN a host machine sits on."""
    in_container = os.path.exists('/.dockerenv')
    found = _local_v4() | _local_v6()
    found |= {n for i, n in _routes() if in_container or i.startswith(('docker', 'br-'))}
    for host in filter(None, hosts):
        try:
            infos = socket.getaddrinfo(host, None)
        except (OSError, UnicodeError):
            continue
        for ip in filter(None, (_ip(info[4][0]) for info in infos)):
            found.add(_net(netguard.embedded_v4(ip) or ip))
    return sorted(found, key=lambda n: (n.version, n))


if __name__ == '__main__':
    sys.exit(main())
