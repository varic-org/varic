"""A row that requires a verified encrypted connection: what each driver is asked for, which
certificates a real handshake accepts, and the sentence for each refusal.

Run from services/:
    python -m unittest integrations.database.tests.test_tls -v

The handshakes are real, against a local socket with generated certificates. A real Postgres
or MySQL behind one is `test_live_*.py`'s job."""

import datetime
import os
import socket
import ssl
import tempfile
import threading
import unittest
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from integrations.database import check, errors, live, mysql, postgres, tls
from integrations.database._fakes import Conn, Cursor, FakeMySQL, FakePostgres

HOST = 'db.example'
SECRETS = {'password': 'hunter2'}
_PEM = serialization.Encoding.PEM


def _issue(name, issuer=None, host=None):
    """`(certificate, key)`: a root, or a server certificate for `host` signed by `issuer`."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    signer, signer_key = issuer or (None, key)
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(signer.subject if signer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=host is None, path_length=None), critical=True)
    )
    if host:
        cert = cert.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
    return cert.sign(signer_key, hashes.SHA256()), key


ROOT = _issue('test root')
OTHER_ROOT = _issue('another root')
SERVER = _issue('server', ROOT, HOST)


def pem(cert) -> str:
    return cert.public_bytes(_PEM).decode()


def _cfg(engine, **over):
    return {'engine': engine, 'host': HOST, 'user': 'ro', 'database': 'app',
            'verify_tls': 'true', 'ca_certificate': pem(ROOT[0]), **over}  # fmt: skip


class Handshake(unittest.TestCase):
    """`tls.context`, the trust MySQL is given."""

    def _shake(self, **over):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        chain = os.path.join(folder.name, 'server.pem')
        with open(chain, 'wb') as fh:
            fh.write(SERVER[0].public_bytes(_PEM))
            fh.write(SERVER[1].private_bytes(
                _PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))  # fmt: skip
        serving = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        serving.load_cert_chain(chain)
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)

        def serve():
            try:
                serving.wrap_socket(theirs, server_side=True).close()
            except OSError:
                theirs.close()

        server = threading.Thread(target=serve)
        server.start()
        self.addCleanup(server.join)
        # The address a cloud server dials is what PyMySQL passes: it must not be what is checked.
        secured = tls.context(_cfg('mysql', **over)).wrap_socket(ours, server_hostname='10.0.0.7')
        self.addCleanup(secured.close)

    def test_the_rows_own_root_and_host_are_accepted_whatever_address_is_dialled(self):
        self._shake()

    def test_another_root_the_public_roots_and_another_host_are_refused(self):
        for over in (
            {'ca_certificate': pem(OTHER_ROOT[0])},
            {'ca_certificate': ''},
            {'host': 'other.example'},
        ):
            with self.subTest(over=list(over)), self.assertRaises(ssl.SSLCertVerificationError):
                self._shake(**over)


class WhatEachDriverIsAsked(unittest.TestCase):
    def _dial(self, module, fake, cfg):
        seen = {}
        driver = fake(Conn(Cursor()))
        real = driver.connect

        def connect(**kw):
            if os.path.exists(kw.get('sslrootcert', '')):
                with open(kw['sslrootcert']) as fh:
                    seen['roots'] = fh.read()
            return real(**kw)

        driver.connect = connect
        with mock.patch.object(module, '_driver', lambda: driver):
            live.LiveDatabaseBackend(cfg, SECRETS).run_sql('select 1')
        return driver.connect_kwargs, seen

    def test_postgres_verifies_the_certificate_and_the_host(self):
        kw, seen = self._dial(postgres, FakePostgres, _cfg('postgres'))
        self.assertEqual((kw['sslmode'], kw['gssencmode']), ('verify-full', 'disable'))
        self.assertEqual(seen['roots'].strip(), pem(ROOT[0]).strip())
        self.assertFalse(os.path.exists(kw['sslrootcert']), 'the temporary file is removed')

    def test_postgres_with_no_certificate_trusts_the_public_roots(self):
        import certifi

        kw, _ = self._dial(postgres, FakePostgres, _cfg('postgres', ca_certificate=''))
        self.assertEqual(kw['sslrootcert'], certifi.where())
        self.assertTrue(os.path.exists(certifi.where()))

    def test_mysql_requires_a_verified_certificate(self):
        kw, _ = self._dial(mysql, FakeMySQL, _cfg('mysql'))
        self.assertEqual((kw['ssl'].verify_mode, kw['ssl'].check_hostname, kw['ssl'].host),
                         (ssl.CERT_REQUIRED, True, HOST))  # fmt: skip

    def test_a_row_that_does_not_ask_keeps_the_drivers_default(self):
        for verify in ('false', '', None):
            for module, fake, engine in (
                (postgres, FakePostgres, 'postgres'),
                (mysql, FakeMySQL, 'mysql'),
            ):
                with self.subTest(engine=engine, verify=verify):
                    kw, _ = self._dial(module, fake, _cfg(engine, verify_tls=verify))
                    self.assertFalse({'ssl', 'sslmode', 'sslrootcert'} & set(kw))


class Refusals(unittest.TestCase):
    def test_an_unreadable_certificate_is_refused_before_anything_is_dialled(self):
        for engine in ('postgres', 'mysql'):
            for text in ('nonsense', '-----BEGIN CERTIFICATE-----\nAAAA\n', 'certificat-é'):
                with self.subTest(engine=engine, text=text):
                    why = check.check(_cfg(engine, ca_certificate=text), SECRETS, private_ok=True)
                    self.assertEqual(why, tls.BAD_CA)

    def test_what_postgres_says(self):
        class OperationalError(Exception):
            pgcode = None

        prefix = f'connection to server at "{HOST}" (10.0.0.7), port 5432 failed: '
        for text, says in (
            ('server does not support SSL, but SSL was required', tls.NO_ENCRYPTION),
            ('SSL error: certificate verify failed', tls.UNVERIFIED),
            (f'server certificate for "x" does not match host name "{HOST}"', tls.UNVERIFIED),
            ('Connection refused', live.UNREACHABLE),
        ):
            self.assertEqual(postgres.refusal(OperationalError(prefix + text), 10), says)

    def test_what_mysql_says(self):
        wrapped = Exception(2003, "Can't connect")
        wrapped.original_exception = ssl.SSLCertVerificationError(1, 'certificate verify failed')
        self.assertEqual(mysql.refusal(wrapped, 10), tls.UNVERIFIED)
        self.assertEqual(mysql.refusal(Exception(2026, 'SSL is required'), 10), tls.NO_ENCRYPTION)
        self.assertEqual(mysql.refusal(Exception(2003, "Can't connect"), 10), live.UNREACHABLE)

    def test_no_sentence_is_blanked_by_the_scrubber(self):
        from llm_core.runtime import scrub

        for sentence in (tls.BAD_CA, tls.NO_ENCRYPTION, tls.UNVERIFIED):
            self.assertFalse([w for w in scrub._LEAKY_WORDS if w in sentence.lower()], sentence)


class Check(unittest.TestCase):
    def test_it_asks_one_read_only_question_and_answers_with_the_reason_or_nothing(self):
        cursor = Cursor()
        conn = Conn(cursor)
        with mock.patch.object(postgres, '_driver', lambda: FakePostgres(conn)):
            self.assertEqual(check.check({'host': HOST}, SECRETS, private_ok=True), '')
        self.assertEqual(cursor.executed, ['SELECT 1 AS ok'])
        self.assertEqual((conn.session['readonly'], conn.rollbacks, conn.commits), (True, 1, 0))
        self.assertEqual(check.check({}, SECRETS, private_ok=True), live.NO_HOST)
        with mock.patch.object(
            live.LiveDatabaseBackend, 'fetch', side_effect=errors.DatabaseError(live.UNREACHABLE)
        ):
            self.assertEqual(
                check.check({'host': HOST}, SECRETS, private_ok=True), live.UNREACHABLE
            )

    def test_on_a_server_a_private_host_is_refused_and_nothing_is_dialled(self):
        with mock.patch.object(postgres, '_driver') as driver:
            why = check.check({'host': '10.0.0.7'}, SECRETS, private_ok=False)
        self.assertTrue(why)
        driver.assert_not_called()
