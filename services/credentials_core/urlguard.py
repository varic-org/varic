"""Which server addresses a validation may even TRY — and the answer depends on the plane.

Split out of `validate.py` (287 lines, ceiling 500) at a real seam rather than for room:
everything here is pure policy about a string, decided BEFORE any request leaves the
process, while its caller is the one thing in this package allowed to touch a network. That
also makes the interesting case testable without a transport at all.

THE ASYMMETRY IS THE FEATURE. `http://localhost:11434` is the NORMAL address for a project
running on the user's own machine — that is where Ollama and LM Studio publish — and a
laptop calling its own port reaches nothing it was not already holding. The identical string
on the cloud plane means a varic server was told to fetch a URL only varic can see: the
metadata endpoint at 169.254.169.254, a neighbour's admin port, the database. So the cloud
kind refuses loopback, link-local and RFC1918, and requires https on top, because there the
key would otherwise cross a network we do not own. The one exception is the operator's own
allowlist (`private_reach`, R797): a name whose every address is on it is accepted, over plain
http too, since it never leaves their network.

RESOLVED, NOT READ. `http://metadata.evil.example` is a public name with an A record of
169.254.169.254. It passes every textual test there is, so the cloud path asks DNS and judges
the ADDRESSES that come back — all of them, refusing if any one is internal. It is not a
complete SSRF defence (nothing that resolves once and connects later can be), which is why
the probe follows no redirects either: the guard judges the URL it was given, and a 302 is a
second URL nobody judged.

EVERY SENTENCE BELOW IS PUBLISHED. `validate` writes a refusal into `Verdict.error` and
`stamps()` writes that into `public_config` — plaintext on disk, served to the browser — so
these are fixed strings plus, at most, the scheme the user typed (a bounded charset urlparse
will not let contain a header or a quote). The URL itself is never echoed: a user who pastes
`https://user:token@box` into the address field has put a secret in it, and this module has
no way to know they did.
"""

import ipaddress
import socket
from urllib.parse import urlparse

from . import private_reach

_ALLOWED_SCHEMES = ('http', 'https')

#: R6 — every refusal names the thing and the action, under ~200 chars.
NO_URL = (
    'No server address is set. Add the base URL your server listens on — for example '
    'http://localhost:11434 — and check again.'
)
BAD_SCHEME = (
    'A server address has to start with http:// or https://, not {scheme}. '
    'Fix the address and check again.'
)
NO_HOST = (
    'That server address has no host in it. Use the whole URL, for example http://localhost:11434.'
)
# Said for a cloud project, a workspace's chat and the team's server alike: no "project" in it.
CLOUD_NEEDS_HTTPS = (
    'The Varic server has to reach this model server over https:// — plain http would send '
    'its key across the internet in the clear. Use an https address for the server.'
)
UNRESOLVABLE = (
    'That hostname does not resolve. Check the spelling, or use the address the server is '
    'actually published on.'
)
#: R824: a database host is ONE name or address. libpq reads `a,b` as a list of hosts and a
#: `/path` as a Unix socket directory; neither is an address this module can judge.
ONE_HOST = (
    'Use one host name or IP address for the database, not a list or a socket path. '
    'Fix the host and check again.'
)
#: `https://user:token@box/v1` is a legal thing to paste, and the userinfo IS a credential —
#: which would then be written verbatim into `endpoint_base_url`, a plaintext field in the
#: registry file, defeating the three-field split whose whole point is that exactly ONE field
#: is secret (`store/file.py::save` blanks `endpoint_token` and nothing else).
#:
#: REFUSED RATHER THAN MOVED into the key field, and the choice is about what we would have
#: to guess: a bearer token has no username half, so splitting `user:pass` means deciding
#: which half is the key for every server flavour in this family — and a silent move stores
#: an address the user never typed. A refusal costs one sentence, names the field the form
#: already has, and keeps the secret out of the plaintext store entirely. The address itself
#: is never echoed back: it is the thing holding the secret.
URL_HAS_CREDENTIALS = (
    'That address has a username or password in it. Put the key in the API key field instead '
    'and use just the server address — for example http://localhost:11434.'
)

#: Not this module's verdict — it is raised by the probe next door — but the same discipline
#: and the same reader, so the vocabulary lives in one place. The name is an exception CLASS;
#: a library's message quotes the request, and the request carries the key.
UNREACHABLE = 'Could not reach your server ({name}). Check it is running and reachable from here.'


def judge(base_url, *, private_ok):
    """`(refusal, addresses)`: the sentence refusing this address (or None), and on the
    cloud plane the resolved addresses it judged — what a long run pins (`pin_for`).

    `private_ok` is the PLANE, passed as the property that actually matters rather than as a
    mode string this module would have to interpret. Its caller is two one-line functions
    registered per kind, so the choice is made by the registry and cannot be forgotten.
    """
    url = (base_url or '').strip()
    if not url:
        return NO_URL, ()
    try:
        parsed = urlparse(url)
    except ValueError:
        # urlparse RAISES on a malformed IPv6 literal (`http://[::1`), which is a paste a
        # person makes. Everything in this module's contract is "return the sentence", so an
        # unparseable address is a refusal, not a traceback in the caller's route.
        return NO_HOST, ()
    if parsed.scheme not in _ALLOWED_SCHEMES:
        # A bare `localhost:11434` parses as scheme 'localhost', which is the same mistake
        # with a different shape, and this sentence names the fix for both.
        return BAD_SCHEME.format(scheme=f'{parsed.scheme}://' if parsed.scheme else 'that'), ()
    if not parsed.hostname:
        return NO_HOST, ()
    if parsed.username or parsed.password:
        # BEFORE the plane split, because a pasted secret is the same defect on both.
        return URL_HAS_CREDENTIALS, ()
    if private_ok:
        # The local plane stops here ON PURPOSE. No lookup: a machine that is offline still
        # runs its own server, and paying a DNS round trip would fail the probe for a server
        # answering perfectly on the loopback interface a metre away.
        return None, ()
    policy = private_reach.current()
    # Resolved before the https rule even for http: a private address gets its own sentence
    # (R797), the https one is for what would cross the internet.
    try:
        addresses = socket.getaddrinfo(parsed.hostname, None)
    except OSError:
        plain = parsed.scheme != 'https' and not policy.set
        return (CLOUD_NEEDS_HTTPS if plain else UNRESOLVABLE), ()
    found = tuple(dict.fromkeys(info[4][0] for info in addresses))
    for raw in found:
        code = _internal(raw) and policy.refused(raw)
        if code:
            return private_reach.refusal(code, parsed.hostname), ()
    # R797: plain http only when EVERY address is one the operator allowed; a public one
    # still carries the key across the internet.
    if parsed.scheme != 'https' and not private_reach.plain_http_ok(found):
        return CLOUD_NEEDS_HTTPS, ()
    return None, found


def judge_host(host):
    """`(refusal, addresses)` for a bare host -- a database's -- on the cloud plane: `judge`'s
    rule without the URL around it (R824). Every address it resolves to is judged, and the
    caller dials the first one, so the driver never makes a second lookup of its own.

    NOTHING UNJUDGED IS DIALLED. A name that does not resolve here is refused rather than handed
    to the driver, whose own lookup could answer differently (a SERVFAIL, then 127.0.0.1).
    """
    name = (host or '').strip()
    if not name:
        return NO_HOST, ()
    if any(c in name for c in ',/\\') or any(c.isspace() for c in name):
        return ONE_HOST, ()
    try:
        infos = socket.getaddrinfo(name, None)
    except (OSError, UnicodeError):
        return UNRESOLVABLE, ()
    found = tuple(dict.fromkeys(info[4][0] for info in infos))
    if not found:
        return UNRESOLVABLE, ()
    policy = private_reach.current()
    for raw in found:
        code = _internal(raw) and policy.refused(raw)
        if code:
            return private_reach.refusal(code, name), ()
    return None, found


def http_note(base_url, addresses):
    """The note for an address `judge` accepted on the cloud plane (`addresses` set) over plain
    http -- only ever an allowed private one (R797 item 5) -- else ''."""
    parsed = urlparse((base_url or '').strip())
    if not addresses or parsed.scheme != 'http':
        return ''
    return private_reach.refusal(private_reach.PLAIN_HTTP, parsed.hostname)


def refuse(base_url, *, private_ok):
    """The sentence refusing this address, or None when it may be probed."""
    return judge(base_url, private_ok=private_ok)[0]


def pin_for(base_url, addresses):
    """`(hostname, ip)` a run dials for its whole life, or None (the local plane, or an
    address already given as an IP). The first address that passed the judgement."""
    host = urlparse(canonical(base_url)).hostname
    if not addresses or not host:
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        return host, addresses[0]


def canonical(base_url):
    """THE ONE normalisation of a typed server address. Every reader of the stored value
    calls this — the probe below, `llm_core/providers/base._base_url` on the wire, and
    `orchestrator/web_endpoint.save_endpoint` on the way into the store.

    ONE FUNCTION BECAUSE THERE WERE THREE, and they disagreed three separate times. The save
    stored the RAW typed string; `_base_url` did `.strip().rstrip('/')`; the probe rebuilt
    from the parse and dropped the query and the fragment. So `http://box:11434/#` tested
    green against `/v1/models` and then posted to `/#/v1/messages`, which httpx dials as `/`.
    Whitespace was fixed once and the fragment once, and the three rules stayed divergent —
    which is why this is now a function three call sites share rather than a rule three
    call sites remember. `test_urlguard.OneNormaliserOrNone` fails if a second one appears.

    A base URL is a PREFIX, so a query or a fragment cannot be part of one: both are dropped
    rather than carried into a path they would swallow. TOTAL, never raising — an address
    `urlparse` refuses (`http://[::1`) or that carries no host comes back stripped but
    otherwise as typed, because `refuse()` is what turns those into a sentence and a
    canonicaliser that raised would put a traceback in front of that sentence.
    """
    raw = (base_url or '').strip()
    if not raw:
        return ''
    try:
        parsed = urlparse(raw)
    except ValueError:
        return raw
    if not parsed.scheme or not parsed.netloc:
        return raw
    path = parsed.path.rstrip('/')
    # A TRAILING `/v1` IS ABSORBED. Every dialler here appends its own version segment
    # (`serverprobe.MODELS_PATH`, `wire_chat.CHAT_PATH`, `wire_messages`), and
    # `https://host/v1` is the form every OpenAI-compatible client asks for — the openai
    # SDK's `base_url`, every curl example, the line a person copies off their own
    # server's README. Without this, that spelling was dialled as `/v1/v1/models`, and
    # the 404 came back as a sentence blaming the ADDRESS: "your server does not list
    # what it serves". It does; we asked the wrong door twice.
    #
    # ONE segment, and only when it is exactly `v1`: a gateway mounted at
    # `/anthropic/v1` keeps its prefix (`serverprobe` has its own note about that host),
    # and `/v1beta` is a different path, not this one.
    if path.endswith('/v1'):
        path = path[: -len('/v1')]
    return f'{parsed.scheme}://{parsed.netloc}{path}'


_LOOPBACK = {'localhost': '127.0.0.1', '::1': '127.0.0.1'}


def same_server(a, b) -> bool:
    """Whether two addresses name ONE server: the canonical form (above), and also
    `localhost` = `127.0.0.1`, a trailing slash and the `/v1` an SDK adds. What a key and the
    Test results kept under it follow -- re-typing a server another way keeps both."""

    def identity(url):
        parts = urlparse(canonical(url))
        host = _LOOPBACK.get(parts.hostname or '', parts.hostname or '')
        path = parts.path.rstrip('/').removesuffix('/v1').rstrip('/')
        return (parts.scheme, host, parts.port, path)

    try:
        return bool(a) and bool(b) and identity(a) == identity(b)
    except ValueError:
        return canonical(a) == canonical(b)


def probe_url(base_url, path):
    """The canonical base plus `path` — the one URL shape anything here dials."""
    return canonical(base_url) + path


def openai_base(base_url):
    """The base an openai-SDK client (pi) is handed: it appends `/chat/completions` and no
    version, so the `/v1` that `canonical` absorbed goes back on. Same URL `probe_url` dials."""
    return probe_url(base_url, '/v1')


def messages_base(base_url):
    """The base an Anthropic-SDK client (pi on the Messages wire) is handed: it appends
    `/v1/messages` itself, so the base carries no version — the canonical address, which is
    what `probe_url(base, '/v1/messages')` dials too."""
    return canonical(base_url)


def agent_url(base_url, wire):
    """`(base, path)` pi is handed and dials on this connection's `wire`, for the agent
    check and `agents_core.login.endpoint` alike, so the two cannot diverge (H1)."""
    if wire == 'messages':
        return messages_base(base_url), '/v1/messages'
    return openai_base(base_url), '/chat/completions'


def without_credentials(base_url):
    """`base_url` with any `user:password@` taken off — the form that is safe to WRITE DOWN.

    `refuse()` above keeps userinfo out of a new connection, but a project that stored one
    before that existed has a credential sitting in plaintext in `~/.varic`, and the file
    is rewritten on every save. So the store launders it on the way out, the same
    type-enforced way `save()` blanks every other secret: the address survives, the secret
    does not, and the server's own 401 sends the user back to the form to paste the key into
    the field that is actually sealed.

    Here rather than in the store, because this is the third question about the same string
    (canonicalise, judge, publish) and the answers belong in one file.
    """
    try:
        parsed = urlparse(canonical(base_url))
        if not (parsed.username or parsed.password):
            return canonical(base_url)
        host = parsed.hostname or ''
        # urlparse hands an IPv6 literal back WITHOUT its brackets, and a bare `::1` in a
        # URL is a host with a port that is not a port.
        host = f'[{host}]' if ':' in host else host
        port = f':{parsed.port}' if parsed.port else ''
    except ValueError:
        # An address urlparse cannot read is one nothing can dial. Dropping it is safer than
        # writing back bytes we could not parse and therefore cannot promise carry no secret.
        return ''
    return f'{parsed.scheme}://{host}{port}{parsed.path}'


_NAT64 = ipaddress.ip_network('64:ff9b::/96')


def _internal(raw):
    """True for an address only the machine making the call can reach.

    `is_private` already covers loopback, link-local and the reserved blocks, and the three
    are named anyway: 169.254.169.254 is the cloud metadata endpoint and the reason this
    function exists, and a reader must not have to know that it is inside `is_private` to
    believe it is covered. An IPv4-mapped IPv6 form (`::ffff:169.254.169.254`) answers True
    to the same checks, which is why there is no separate branch for it.

    UNPARSEABLE FAILS CLOSED. A scoped IPv6 address (`fe80::1%lo0`) loses its zone here, and
    anything else the resolver hands back that is not an address is a case nobody predicted
    — neither is a reason to let a cloud server dial it.
    """
    try:
        ip = ipaddress.ip_address(raw.split('%')[0])
    except ValueError:
        return True
    # `not is_global` IS THE RULE; the rest is documentation of what it already covers.
    # Two reasons it is not the union of the named properties. 100.64.0.0/10 (RFC 6598,
    # carrier-grade NAT) is neither private nor reserved by those properties, and on a
    # rented box it reaches the provider's own infrastructure — so the named union let it
    # through. And CPython has moved ranges in and out of `is_private` across 3.12/3.13,
    # which means the named union enforces a DIFFERENT POLICY on a different base image,
    # silently. `is_global` is defined against the IANA special-purpose registry instead.
    # NAT64 (64:ff9b::/96) is "global" to the registry, yet a gateway turns it into the IPv4
    # address in its last 32 bits -- 169.254.169.254 included. Refused whole.
    return (
        not ip.is_global
        or ip in _NAT64
        or (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    )
