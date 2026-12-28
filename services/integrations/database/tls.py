"""`Require a verified encrypted connection`: what a row asks for, and the trust each driver gets.

Ticked (`verify_tls`), the server's certificate must chain to a trusted root and name the host
on the connection, or nothing is sent. The root is the row's own CA certificate when it holds
one, and then only that one; else the public roots shipped with the app (certifi), so the
answer is the same on every machine. Unticked, the driver's default stands: encrypted when the
server offers it, unverified."""

import contextlib
import os
import ssl
import tempfile

from .errors import DatabaseError

BAD_CA = (
    'the CA certificate on this connection could not be read — paste the whole PEM text, '
    'from BEGIN CERTIFICATE to END CERTIFICATE'
)
NO_ENCRYPTION = (
    'the database does not offer an encrypted connection, and this connection requires one'
)
UNVERIFIED = (
    "the database's certificate could not be verified — check that the host matches the "
    'certificate, and add the CA certificate if the database uses its own'
)


def required(public_config) -> bool:
    return str(public_config.get('verify_tls') or '').strip().lower() == 'true'


def _trust(public_config) -> dict:
    pem = str(public_config.get('ca_certificate') or '').strip()
    if pem:
        return {'cadata': pem + '\n'}
    import certifi

    return {'cafile': certifi.where()}


class _NamedContext(ssl.SSLContext):
    """Verifies the host on the connection whatever address the driver dials: a server dials the
    address it judged (`live._connect`), which no certificate names."""

    host = ''

    def wrap_socket(self, sock, *args, **kw):
        return super().wrap_socket(sock, *args, **{**kw, 'server_hostname': self.host})


def context(public_config) -> ssl.SSLContext:
    ctx = _NamedContext(ssl.PROTOCOL_TLS_CLIENT)  # certificate required, host name checked
    ctx.host = (public_config.get('host') or '').strip()
    try:
        ctx.load_verify_locations(**_trust(public_config))
    except (ssl.SSLError, ValueError, TypeError):  # TypeError: text that is not ASCII
        raise DatabaseError(BAD_CA) from None
    return ctx


@contextlib.contextmanager
def root_file(public_config):
    """The trusted roots as a file, for a driver that takes a path and reads it at connect."""
    context(public_config)  # an unreadable certificate is refused in our words, before the dial
    trust = _trust(public_config)
    if 'cafile' in trust:
        yield trust['cafile']
        return
    fd, path = tempfile.mkstemp(prefix='varic-ca-', suffix='.pem')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(trust['cadata'])
        yield path
    finally:
        os.unlink(path)
