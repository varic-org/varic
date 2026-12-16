"""A MongoDB connection string, as Varic is willing to hand it to the server it runs.

The string is the person's secret, so nothing here echoes it: every sentence names an
option or a host, never the string. `parse` is the one reader; the rest rebuild from it.

ON A CLOUD PROJECT (`private_ok=False`) three things happen that a local project skips — the
same split `urlguard` makes, because a laptop dialling its own network reaches nothing it was
not already holding:

  - options that would make Varic's server act as ITSELF are refused: the AWS / OIDC /
    Kerberos / X.509 sign-ins (its cloud identity, its tickets, its certificates) and every
    option naming a file on its disk;
  - `mongodb+srv://` is resolved HERE (`resolve(host)` -> SRV targets + TXT), so the driver is
    handed a plain seed list and nothing it was not shown; TXT may set `authSource` and
    `replicaSet` only, as the SRV spec allows, and `loadBalanced` or anything else is refused;
  - Varic's relay is added (`with_proxy`), so every host the driver reaches — seeds, SRV
    targets, members a replica set advertises — is judged by `urlguard.judge_host` first.
"""

import re
from dataclasses import dataclass, field
from urllib.parse import quote, unquote

SCHEMES = ('mongodb://', 'mongodb+srv://')

NOT_MONGODB = 'the connection string has to start with mongodb:// or mongodb+srv://'
NO_HOST = 'the connection string names no host'
SRV_ONE_HOST = 'a mongodb+srv:// connection string names one host, with no port'
SRV_UNRESOLVED = 'could not look up {host} (its mongodb+srv records): {why}'
SRV_EMPTY = '{host} has no mongodb+srv records'
SRV_OUTSIDE = '{host} points to {target}, outside its own domain'
TXT_OPTION = '{host} sets {option} in its TXT record, which Varic does not accept'
CLOUD_SIGN_IN = (
    'a cloud project can’t use authMechanism={mechanism}: it would sign in as Varic’s server. '
    'Use a database user in the connection string.'
)
CLOUD_FILE = 'a cloud project can’t use {option}: it names a file on Varic’s server'
CLOUD_OWNED = 'the connection string can’t set {option}: Varic routes a cloud project’s connection'
ENCODED_OPTION = (
    'an option name in the connection string can’t contain %: write {option} out plainly'
)

#: Sign-ins that are the HOST's identity rather than the person's (Q-H).
HOST_IDENTITY = frozenset({'mongodb-aws', 'mongodb-oidc', 'gssapi', 'mongodb-x509'})
#: Options that name a file on the machine running the driver.
FILE_OPTIONS = frozenset(
    o.lower()
    for o in (
        'tlsCAFile', 'tlsCertificateKeyFile', 'tlsCertificateKeyFilePassword', 'tlsCRLFile',
        'sslCA', 'sslCert', 'sslKey', 'sslPEMKeyFile', 'sslPEMKeyPassword', 'sslCRL',
    )
)  # fmt: skip
#: Options only Varic sets on a cloud project: the relay's, and the SRV lookup it now owns.
OWNED_OPTIONS = frozenset(
    o.lower()
    for o in ('proxyHost', 'proxyPort', 'proxyUsername', 'proxyPassword', 'srvServiceName',
              'srvMaxHosts')
)  # fmt: skip
TXT_ALLOWED = {'authsource': 'authSource', 'replicaset': 'replicaSet'}


class UriRefused(Exception):
    """`str()` is the sentence; it never contains the string itself."""


@dataclass
class Uri:
    srv: bool
    userinfo: str  # as typed (percent-encoded), '' for none
    hosts: list  # ['host', 'host:port', '[::1]:27017']
    path: str  # '' or the database, as typed
    options: list = field(default_factory=list)  # [(key, value)] in order, as typed

    def option(self, key):
        key = key.lower()
        return next((v for k, v in self.options if k.lower() == key), None)

    def __str__(self):
        scheme = SCHEMES[1] if self.srv else SCHEMES[0]
        user = f'{self.userinfo}@' if self.userinfo else ''
        query = '&'.join(f'{k}={v}' for k, v in self.options)
        return f'{scheme}{user}{",".join(self.hosts)}/{self.path}' + (f'?{query}' if query else '')


def parse(text) -> Uri:
    text = (text or '').strip()
    scheme = next((s for s in SCHEMES if text.lower().startswith(s)), None)
    if scheme is None:
        raise UriRefused(NOT_MONGODB)
    rest, _, query = text[len(scheme) :].partition('?')
    userinfo, _, hostpath = rest.rpartition('@')
    hosts, _, path = hostpath.partition('/')
    hosts = [h for h in hosts.split(',') if h]
    if not hosts:
        raise UriRefused(NO_HOST)
    options = [tuple(pair.partition('=')[::2]) for pair in re.split('[&;]', query) if pair]
    # The driver percent-decodes option names before matching them, so `auth%4Dechanism`
    # would slip past every name check in `prepare`.
    for key, _ in options:
        if '%' in key:
            raise UriRefused(ENCODED_OPTION.format(option=unquote(key)))
    return Uri(scheme == SCHEMES[1], userinfo, hosts, path, options)


def hosts_of(text) -> str:
    """The hosts, no user and no options: what a row may show as `public_config.hosts`."""
    return ','.join(parse(text).hosts)


def prepare(text, private_ok, resolve) -> Uri:
    """The string the server is handed. `resolve(host)` -> `{'srv': [{name, port}], 'txt':
    [str]}` is asked only for a cloud project's `mongodb+srv://`."""
    uri = parse(text)
    if private_ok:
        return uri
    for key, value in uri.options:
        low = key.lower()
        if low == 'authmechanism' and unquote(value).lower() in HOST_IDENTITY:
            raise UriRefused(CLOUD_SIGN_IN.format(mechanism=unquote(value).upper()))
        if low in FILE_OPTIONS:
            raise UriRefused(CLOUD_FILE.format(option=key))
        if low in OWNED_OPTIONS:
            raise UriRefused(CLOUD_OWNED.format(option=key))
    return _seeded(uri, resolve) if uri.srv else uri


def _seeded(uri, resolve) -> Uri:
    if len(uri.hosts) != 1 or ':' in uri.hosts[0]:
        raise UriRefused(SRV_ONE_HOST)
    host = uri.hosts[0].lower().rstrip('.')
    answer = resolve(host)
    targets = answer.get('srv') or []
    if not targets:
        raise UriRefused(SRV_EMPTY.format(host=host))
    parent = host.partition('.')[2]
    seeds = []
    for target in targets:
        name = str(target['name']).lower().rstrip('.')
        if not parent or not name.endswith(f'.{parent}'):
            raise UriRefused(SRV_OUTSIDE.format(host=host, target=name))
        seeds.append(f'{name}:{int(target["port"])}')
    have = {k.lower() for k, _ in uri.options}
    extra = []
    for record in answer.get('txt') or []:
        for pair in filter(None, record.split('&')):
            key, _, value = pair.partition('=')
            canonical = TXT_ALLOWED.get(key.lower())
            if canonical is None:
                raise UriRefused(TXT_OPTION.format(host=host, option=key))
            if key.lower() not in have:
                extra.append((canonical, quote(unquote(value), safe='')))
    if not have & {'tls', 'ssl'}:
        extra.append(('tls', 'true'))
    return Uri(False, uri.userinfo, seeds, uri.path, [*uri.options, *extra])


def with_proxy(uri, relay) -> Uri:
    """`uri` sent through `relay` (`credentials_core.socks_relay.SocksRelay`)."""
    proxy = [
        ('proxyHost', '127.0.0.1'),
        ('proxyPort', str(relay.port)),
        ('proxyUsername', quote(relay.username, safe='')),
        ('proxyPassword', quote(relay.password, safe='')),
    ]
    return Uri(uri.srv, uri.userinfo, uri.hosts, uri.path, [*uri.options, *proxy])


_USERINFO = re.compile(r'(mongodb(?:\+srv)?://)[^@/\s]*@', re.IGNORECASE)
_PROXY_PASSWORD = re.compile(r'(proxyPassword=)[^&\s"\']*', re.IGNORECASE)


def redact(text) -> str:
    """`text` with every connection string's user part and the relay's password blanked."""
    return _PROXY_PASSWORD.sub(r'\1[redacted]', _USERINFO.sub(r'\1[redacted]@', str(text)))
