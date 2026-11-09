"""Allowlist HTTP CONNECT forward proxy for the cage (docs/CAGE_DESIGN.md §3.1, §3.2).

Filters HTTP CONNECT on the requested host against a curated allowlist; a non-allowlisted
host gets a 403 whose body carries BLOCK_SENTINEL so the install phase can classify the
failure as `install_egress_blocked` (§3.2 tier 3). HTTPS is opaque past the CONNECT host,
so filtering is host-granular — acceptable (§3.1).

This proxy runs in the boot box's TRUSTED zone — OUTSIDE the cage. It does NOT execute
attacker code, so a tight self-owned implementation is fine.

DEPLOY REQUIREMENT (live-gate validated): the box running this proxy must have NO route to
the prod core network — it can reach the public internet and NOTHING internal. Even an
allowlisted request must not be able to touch DB/redis (§3.1). Egress enforcement is
TOPOLOGICAL: the phase-1 container sits in a netns whose only route is to this proxy (no
default route, no DNS). THIS proxy is the boundary — NOT npmrc / HTTP_PROXY env, which
untrusted postinstall scripts can and will override (§2.4, §3.1). The env hint just points
the package manager here; the netns is what makes it the only reachable address.
"""

import os
import socket
import socketserver
import threading

# Curated tier-2 allowlist (§3.2 decision #2). Tight by default; expand ONLY from real basket
# misses; NEVER wildcard. Each host serves only its own artifacts (open-redirect risk, §7).
DEFAULT_ALLOWLIST = frozenset(
    {
        'registry.npmjs.org',  # npm
        'registry.yarnpkg.com',  # yarn
        'playwright.download.prss.microsoft.com',  # playwright browser CDN
        'cdn.playwright.dev',  # playwright browser CDN (alt)
        'github.com',  # release assets (sharp/libvips, prebuilds)
        'objects.githubusercontent.com',  # github release object store
        'nodejs.org',  # node-gyp headers
    }
)

BLOCK_SENTINEL = 'VARIC_EGRESS_BLOCKED'  # machine tag in the 403 body → install_egress_blocked
DEFAULT_PORT = 8118
# Package egress is HTTPS only. A CONNECT to any other port (22/25/3306/6379/…) is refused, so an
# allowlisted host can't be abused as a jump to a non-web service.
ALLOWED_PORTS = frozenset({443})
_UPSTREAM_TIMEOUT_S = 10
_CHUNK = 65536


def load_allowlist(env=None) -> frozenset:
    """The active allowlist. `VARIC_CAGE_EGRESS_ALLOWLIST` (comma-separated) REPLACES the
    default — explicit, never merges, so an override can't silently widen egress. Entries with a
    '*' are DROPPED: matching is exact-only, and a wildcard literal must never become live if a
    future refactor adds suffix matching."""
    raw = (env if env is not None else os.environ).get('VARIC_CAGE_EGRESS_ALLOWLIST')
    if not raw or not raw.strip():
        return DEFAULT_ALLOWLIST
    return frozenset(h.strip().lower() for h in raw.split(',') if h.strip() and '*' not in h)


def parse_connect_host(request_line: str) -> tuple[str, int] | None:
    """Parse 'CONNECT registry.npmjs.org:443 HTTP/1.1' → ('registry.npmjs.org', 443).
    Handles the IPv6 bracket form '[::1]:443'. Default port 443. None if not a valid CONNECT."""
    parts = (request_line or '').split()
    if len(parts) < 2 or parts[0].upper() != 'CONNECT':
        return None
    authority = parts[1]
    if authority.startswith('['):  # IPv6 literal: [host]:port
        host, sep, rest = authority[1:].partition(']')
        port_str = rest[1:] if rest.startswith(':') else '443'
    elif ':' in authority:
        host, _, port_str = authority.rpartition(':')
    else:
        host, port_str = authority, '443'
    if not host:
        return None
    try:
        port = int(port_str)
    except ValueError:
        return None
    if not 0 < port <= 65535:
        return None
    return host.lower(), port


def host_allowed(host: str, allowlist) -> bool:
    """EXACT membership only. Suffix/wildcard matching is deliberately refused: 'evil-github.com'
    or 'github.com.attacker.net' must never match 'github.com'."""
    return host.lower() in allowlist


def allow_response() -> bytes:
    return b'HTTP/1.1 200 Connection Established\r\n\r\n'


def deny_response(host: str, reason: str | None = None) -> bytes:
    detail = reason or f'host {host!r} is not on the cage egress allowlist'
    body = f'{BLOCK_SENTINEL}: {detail}'.encode()
    return (
        b'HTTP/1.1 403 Forbidden\r\n'
        b'Content-Type: text/plain\r\n'
        b'Connection: close\r\n'
        b'Content-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body
    )


def bad_request_response() -> bytes:
    return b'HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n'


def screen_connect(request_line: str, allowlist) -> tuple[bool, str | None, int | None, bytes]:
    """The pure host/port decision: (allowed, host, port, response_bytes). Unparseable → 400;
    non-443 port → 403; host off the allowlist → 403 with BLOCK_SENTINEL; allowed → 200. DNS/IP
    screening (rebind guard) happens AFTER this, in the handler (screen_and_pin)."""
    parsed = parse_connect_host(request_line)
    if parsed is None:
        return False, None, None, bad_request_response()
    host, port = parsed
    if port not in ALLOWED_PORTS:
        return False, host, port, deny_response(host, f'port {port} is not allowed (443 only)')
    if not host_allowed(host, allowlist):
        return False, host, port, deny_response(host)
    return True, host, port, allow_response()


def screen_and_pin(host: str) -> str:
    """DNS-rebind / SSRF guard (defense-in-depth beyond the box firewall). Resolve the
    allowlisted host through the SAME Slice-A urlguard the capture path uses — it screens EVERY
    answer against loopback/link-local (169.254.169.254)/RFC1918/v4-in-v6 — and return the vetted
    IP to PIN the upstream connection to (so the address screened is the address dialed, not a
    re-resolve). Raises urlguard.UrlGuardError (ValueError) if any answer is internal."""
    from devtools.urlguard import resolve_and_screen

    return resolve_and_screen(host)[0]


def _read_request_line(sock) -> str:
    """Read up to the first CRLF (or the header terminator), tolerant of chunked arrival. Bounded
    so a client can't stream forever."""
    buf = b''
    while b'\r\n' not in buf and len(buf) < 8192:
        chunk = sock.recv(_CHUNK)
        if not chunk:
            break
        buf += chunk
    return buf.split(b'\r\n', 1)[0].decode('latin-1', errors='ignore')


def _pipe(src, dst) -> None:
    try:
        while True:
            data = src.recv(_CHUNK)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class ProxyHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        try:
            line = _read_request_line(self.request)
            allowed, host, port, response = screen_connect(line, self.server.allowlist)
            if not allowed:
                self.request.sendall(response)
                return
            # DNS-rebind / SSRF pin: resolve+screen, then dial the SCREENED IP (not a re-resolve).
            try:
                pinned_ip = screen_and_pin(host)
            except (
                ValueError
            ) as exc:  # UrlGuardError → allowlisted host resolved to internal/link-local
                self.request.sendall(
                    deny_response(host, f'{host} resolved to a blocked address: {exc}')
                )
                return
            try:
                upstream = socket.create_connection((pinned_ip, port), timeout=_UPSTREAM_TIMEOUT_S)
            except OSError:
                self.request.sendall(b'HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n')
                return
            self.request.sendall(allow_response())
            up = threading.Thread(target=_pipe, args=(self.request, upstream), daemon=True)
            down = threading.Thread(target=_pipe, args=(upstream, self.request), daemon=True)
            up.start()
            down.start()
            up.join()  # block handle() until the tunnel drains, else socketserver
            down.join()  # closes self.request mid-tunnel
            upstream.close()
        except OSError:
            pass  # one hostile client must never crash the server


class AllowlistProxyServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, allowlist=None):
        self.allowlist = allowlist if allowlist is not None else DEFAULT_ALLOWLIST
        super().__init__(server_address, ProxyHandler)


def serve(host: str | None = None, port: int | None = None, allowlist=None) -> None:
    # Bind the CAGE-facing interface only, NOT all interfaces. On the boot box set
    # VARIC_CAGE_PROXY_BIND to the varic-cage-egress bridge gateway IP; default is loopback so a
    # misconfigured deploy fails closed (unreachable) rather than exposing the proxy broadly.
    host = host or os.environ.get('VARIC_CAGE_PROXY_BIND') or '127.0.0.1'
    port = int(os.environ.get('VARIC_CAGE_PROXY_PORT', DEFAULT_PORT)) if port is None else port
    allowlist = load_allowlist() if allowlist is None else allowlist
    server = AllowlistProxyServer((host, port), allowlist)
    print(
        f'cage egress proxy on {host}:{port} — allowlist of {len(server.allowlist)} hosts, '
        f'HTTPS(443)-only, DNS-rebind screened '
        f'(REAL boundary is the phase-1 netns; this proxy just filters CONNECT)'
    )
    server.serve_forever()


def main() -> int:
    serve()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
