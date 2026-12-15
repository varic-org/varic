"""A database integration on a server reaches only what the operator allows (R824).

Run from services/:
    python -m unittest integrations.database.tests.test_live_private -v
"""

import unittest
from unittest import mock

from credentials_core import private_reach, urlguard
from integrations.database import chat_tool, errors, live, postgres
from integrations.database._fakes import Conn, Cursor, FakePostgres

CFG = {'engine': 'postgres', 'host': 'qa-db.corp.example', 'database': 'app', 'user': 'ro'}


def _resolves_to(*addresses):
    infos = [(2, 1, 6, '', (a, 0)) for a in addresses]
    return mock.patch.object(urlguard.socket, 'getaddrinfo', return_value=infos)


def _allowing(raw):
    return mock.patch.object(private_reach, '_installed', private_reach.load(raw, discovered=()))


class _Driver(unittest.TestCase):
    def setUp(self):
        self.driver = FakePostgres(Conn(Cursor()))
        patcher = mock.patch.object(postgres, '_driver', lambda: self.driver)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _refused(self, host, sentence=None):
        backend = live.LiveDatabaseBackend({**CFG, 'host': host}, {}, private_ok=False)
        with self.assertRaises(errors.DatabaseError) as raised:
            backend.run_sql('select 1')
        if sentence is not None:
            self.assertEqual(str(raised.exception), sentence)
        self.assertIsNone(self.driver.connect_kwargs, f'the driver dialled {host!r}')


class AnAllowedPrivateDatabaseConnectsAndAnUnlistedOneIsRefused(_Driver):
    def test_an_allowed_private_database_is_dialled_at_the_address_judged_and_others_refused(self):
        for raw, code in (('', private_reach.NO_LIST), ('10.20.0.0/16', private_reach.NOT_LISTED)):
            with self.subTest(raw=raw), _allowing(raw), _resolves_to('192.168.4.4'):
                self._refused(
                    'qa-db.corp.example', private_reach.refusal(code, 'qa-db.corp.example')
                )
        with _allowing('10.20.0.0/16'), _resolves_to('10.20.3.4'):
            live.LiveDatabaseBackend(CFG, {}, private_ok=False).run_sql('select 1')
        self.assertEqual(self.driver.connect_kwargs['hostaddr'], '10.20.3.4')
        self.assertEqual(self.driver.connect_kwargs['host'], 'qa-db.corp.example')

    def test_a_public_database_still_connects_pinned(self):
        with _allowing(''), _resolves_to('93.184.216.34'):
            live.LiveDatabaseBackend(CFG, {}, private_ok=False).run_sql('select 1')
        self.assertEqual(self.driver.connect_kwargs['hostaddr'], '93.184.216.34')

    def test_one_unlisted_address_among_several_refuses_the_host(self):
        with _allowing('10.20.0.0/16'), _resolves_to('10.20.3.4', '10.99.0.1'):
            self._refused('qa-db.corp.example')

    def test_the_users_own_machine_is_not_screened(self):
        with mock.patch.object(urlguard.socket, 'getaddrinfo', side_effect=AssertionError):
            live.LiveDatabaseBackend({**CFG, 'host': '10.0.0.5'}, {}).run_sql('select 1')
        self.assertNotIn('hostaddr', self.driver.connect_kwargs)

    def test_the_chat_tool_carries_the_plane_to_the_backend(self):
        row = {'id': 1, 'name': 'qa', 'integration': 'database', 'public_config': CFG,
               'secret_config': {}}  # fmt: skip
        reads = chat_tool.Databases([row], private_ok=False)
        with _allowing(''), _resolves_to('192.168.4.4'):
            text, _ = reads.run({'connection': 'qa', 'sql': 'select 1'})
        self.assertIn(private_reach.refusal(private_reach.NO_LIST, 'qa-db.corp.example'), text)
        self.assertIsNone(self.driver.connect_kwargs)


class NothingUnjudgedIsDialled(_Driver):
    def test_a_list_of_hosts_is_refused(self):
        with _allowing(''):
            self._refused('127.0.0.1,127.0.0.1', urlguard.ONE_HOST)
        with _allowing('10.0.0.0/8'):
            self._refused('10.0.0.5,169.254.169.254', urlguard.ONE_HOST)

    def test_a_unix_socket_path_is_refused(self):
        with _allowing('10.0.0.0/8'):
            self._refused('/var/run/postgresql', urlguard.ONE_HOST)

    def test_a_host_that_does_not_resolve_here_is_refused_not_left_to_the_driver(self):
        with (
            _allowing(''),
            mock.patch.object(urlguard.socket, 'getaddrinfo', side_effect=OSError('SERVFAIL')),
        ):
            self._refused('rebind.attacker.example', urlguard.UNRESOLVABLE)

    def test_a_never_allowable_address_is_refused_even_when_listed_around(self):
        with _allowing('10.0.0.0/8 100.64.0.0/10'):
            for host in ('127.0.0.1', '169.254.169.254', '100.100.100.200', '::1'):
                with self.subTest(host=host), _resolves_to(host):
                    self._refused(host, private_reach.refusal(private_reach.NEVER, host))


if __name__ == '__main__':
    unittest.main()
