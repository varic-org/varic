"""A MongoDB connection string as Varic hands it on (`mongodb_uri`).

Run from services/:
    python -m unittest integrations.hosted.tests.test_mongodb_uri -v

Hermetic: the SRV lookup is the `resolve` seam, stubbed. Pinned: a cloud project refuses the
sign-ins that are Varic's own identity and the options naming its files, owns the proxy and
SRV options, and gets a plain seed list for a `mongodb+srv://` name; a local project's string
is untouched; no sentence echoes the string; redaction blanks the user part and the relay's
password.
"""

import unittest

from integrations.hosted import mongodb_uri as u


def _no_lookup(host):
    raise AssertionError(f'looked up {host}')


class Parse(unittest.TestCase):
    def test_round_trip(self):
        text = 'mongodb://ro:p%40ss@a.example:27017,b.example/shop?authSource=admin&tls=true'
        uri = u.parse(text)
        self.assertEqual(uri.hosts, ['a.example:27017', 'b.example'])
        self.assertEqual(uri.userinfo, 'ro:p%40ss')
        self.assertEqual(uri.path, 'shop')
        self.assertEqual(uri.option('AUTHSOURCE'), 'admin')
        self.assertEqual(str(uri), text)

    def test_hosts_carry_no_user(self):
        self.assertEqual(
            u.hosts_of('mongodb://ro:pw@a.example,b.example:1/x'), 'a.example,b.example:1'
        )

    def test_refuses_what_is_not_mongodb(self):
        for text in ('postgres://x@h/db', '', 'mongodb://'):
            with self.subTest(text=text), self.assertRaises(u.UriRefused):
                u.parse(text)


class CloudRules(unittest.TestCase):
    def refused(self, text):
        with self.assertRaises(u.UriRefused) as caught:
            u.prepare(text, False, _no_lookup)
        self.assertNotIn('pw', str(caught.exception))
        return str(caught.exception)

    def test_host_identity_sign_ins_are_refused_on_cloud(self):
        for mech in ('MONGODB-AWS', 'MONGODB-OIDC', 'GSSAPI', 'MONGODB-X509', 'mongodb-aws'):
            with self.subTest(mech=mech):
                said = self.refused(f'mongodb://ro:pw@db.example/?authMechanism={mech}')
                self.assertIn(mech.upper(), said)

    def test_encoded_option_names_are_refused(self):
        for text in (
            'mongodb://ro:pw@db.example/?auth%4Dechanism=MONGODB-AWS',
            'mongodb://ro:pw@db.example/?tls%43AFile=/etc/hosts',
            'mongodb://ro:pw@db.example/?TLS%43aFILE=/etc/hosts',
        ):
            with self.subTest(text=text):
                self.assertIn('can’t contain %', self.refused(text))
                with self.assertRaises(u.UriRefused):
                    u.prepare(text, True, _no_lookup)

    def test_option_names_match_in_any_case(self):
        self.assertIn(
            'MONGODB-AWS', self.refused('mongodb://ro:pw@db.example/?AUTHmechanism=mongodb-aws')
        )
        self.assertIn('TLSCAFILE', self.refused('mongodb://ro:pw@db.example/?TLSCAFILE=/etc/hosts'))

    def test_scram_is_fine_on_cloud(self):
        uri = u.prepare(
            'mongodb://ro:pw@db.example/?authMechanism=SCRAM-SHA-256', False, _no_lookup
        )
        self.assertEqual(uri.hosts, ['db.example'])

    def test_file_options_are_refused_on_cloud(self):
        for option in (
            'tlsCAFile',
            'tlsCertificateKeyFile',
            'tlsCertificateKeyFilePassword',
            'sslPEMKeyFile',
        ):
            with self.subTest(option=option):
                self.assertIn(option, self.refused(f'mongodb://ro:pw@db.example/?{option}=/etc/x'))

    def test_proxy_options_are_varics_on_cloud(self):
        self.assertIn('proxyHost', self.refused('mongodb://ro:pw@db.example/?proxyHost=evil'))

    def test_a_local_project_is_untouched(self):
        text = (
            'mongodb+srv://ro:pw@c.example.net/?authMechanism=MONGODB-AWS&tlsCAFile=/x&proxyHost=y'
        )
        self.assertEqual(str(u.prepare(text, True, _no_lookup)), text)


class Srv(unittest.TestCase):
    ANSWER = {
        'srv': [
            {'name': 'a.c.example.net', 'port': 27017},
            {'name': 'b.c.example.net.', 'port': 27018},
        ],
        'txt': ['authSource=admin&replicaSet=atlas-x'],
    }

    def test_rewritten_to_a_plain_seed_list(self):
        asked = []

        def resolve(host):
            asked.append(host)
            return self.ANSWER

        uri = u.prepare('mongodb+srv://ro:pw@c.example.net/shop?appName=x', False, resolve)
        self.assertEqual(asked, ['c.example.net'])
        self.assertFalse(uri.srv)
        self.assertEqual(
            str(uri),
            'mongodb://ro:pw@a.c.example.net:27017,b.c.example.net:27018/shop'
            '?appName=x&authSource=admin&replicaSet=atlas-x&tls=true',
        )

    def test_the_persons_own_options_beat_txt_and_tls(self):
        uri = u.prepare(
            'mongodb+srv://ro:pw@c.example.net/?authSource=shop&tls=false',
            False,
            lambda h: self.ANSWER,
        )
        self.assertEqual(uri.option('authSource'), 'shop')
        self.assertEqual(uri.option('tls'), 'false')
        self.assertEqual([k for k, _ in uri.options].count('authSource'), 1)

    def test_txt_may_set_nothing_else(self):
        answer = {**self.ANSWER, 'txt': ['loadBalanced=true']}
        with self.assertRaises(u.UriRefused) as caught:
            u.prepare('mongodb+srv://ro:pw@c.example.net/', False, lambda h: answer)
        self.assertIn('loadBalanced', str(caught.exception))

    def test_a_target_outside_the_domain_is_refused(self):
        answer = {'srv': [{'name': 'metadata.internal', 'port': 80}], 'txt': []}
        with self.assertRaises(u.UriRefused) as caught:
            u.prepare('mongodb+srv://ro:pw@c.example.net/', False, lambda h: answer)
        self.assertIn('metadata.internal', str(caught.exception))

    def test_no_records_and_extra_hosts_are_refused(self):
        with self.assertRaises(u.UriRefused):
            u.prepare('mongodb+srv://ro:pw@c.example.net/', False, lambda h: {'srv': [], 'txt': []})
        with self.assertRaises(u.UriRefused):
            u.prepare('mongodb+srv://ro:pw@c.example.net:27017/', False, _no_lookup)


class ProxyAndRedaction(unittest.TestCase):
    def test_proxy_options_are_appended(self):
        relay = type('R', (), {'port': 41000, 'username': 'u-1', 'password': 'p/2'})()
        uri = u.with_proxy(u.parse('mongodb://ro:pw@db.example/?tls=true'), relay)
        self.assertTrue(
            str(uri).endswith(
                '&proxyHost=127.0.0.1&proxyPort=41000&proxyUsername=u-1&proxyPassword=p%2F2'
            )
        )

    def test_redaction(self):
        said = u.redact(
            'failed mongodb+srv://ro:hunter2@c.example.net/?proxyPassword=abc&x=1 and mongodb://a:b@h'
        )
        self.assertNotIn('hunter2', said)
        self.assertNotIn('abc', said)
        self.assertNotIn('a:b@', said)
        self.assertIn('mongodb+srv://[redacted]@c.example.net', said)
