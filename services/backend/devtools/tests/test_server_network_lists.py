"""Settings › About names a worker whose private-network list differs from the app server's
(R824 item 4), and every server-side database caller runs on the cloud plane.

Run: infra/scripts/backend_tests.sh devtools.tests.test_server_network_lists
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from credentials_core import private_reach
from integrations.database import chat_tool

from .. import chat_sources
from ..connection_scope import SYSTEM
from ..factories import mint_host, workspace_for
from ..models import WorkerHost

OBSERVED = '/api/devtools/host/observed/'


def _listing(raw):
    return mock.patch.object(private_reach, '_installed', private_reach.load(raw, discovered=()))


def _check_in(client, bearer, **payload):
    return client.post(
        OBSERVED, {'host_protocol': 2, **payload}, content_type='application/json',
        HTTP_AUTHORIZATION=f'Bearer {bearer}',
    )  # fmt: skip


@override_settings(VARIC_PUBLIC_IP='93.184.216.34')  # no lookup of the app server's IP
class AWorkerWithADifferentListIsNamed(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('owner', 'o@example.com', 'pw')
        self.ws = workspace_for(self.owner)
        self.client.force_login(self.owner)

    def test_same_differs_and_unknown_are_told_apart(self):
        same = private_reach.load('10.20.0.0/16', discovered=()).digest
        hosts = {n: mint_host(self.ws, name=n) for n in ('same', 'other', 'none', 'old')}
        _check_in(self.client, hosts['same'][1], allow_digest=same)
        _check_in(self.client, hosts['other'][1], allow_digest='0' * 16)
        _check_in(self.client, hosts['none'][1], allow_digest='')
        _check_in(self.client, hosts['old'][1])  # an agent that predates the digest
        with _listing('10.20.0.0/16'):
            body = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/server-network/').json()
        self.assertEqual(
            {w['name']: w['list_matches'] for w in body['workers']},
            {'same': True, 'other': False, 'none': False, 'old': None},
        )

    def test_an_old_agent_leaves_the_stored_digest_alone(self):
        host, bearer = mint_host(self.ws, name='box')
        _check_in(self.client, bearer, allow_digest='abc')
        _check_in(self.client, bearer)
        self.assertEqual(WorkerHost.objects.get(pk=host.pk).allow_digest, 'abc')


class ServerDatabaseCallersAreOnTheCloudPlane(TestCase):
    """The plane is the backend's own (`local_box.on_this_computer`), never a row's."""

    @override_settings(BOX_RPC_TRANSPORT='http')
    def test_a_server_screens_chat_s_databases(self):
        with mock.patch.object(chat_sources, 'rows_of', return_value=[]):
            self.assertFalse(chat_sources.databases_for(object(), None, actor=SYSTEM).private_ok)

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_the_users_own_machine_does_not(self):
        with mock.patch.object(chat_sources, 'rows_of', return_value=[]):
            reads = chat_sources.databases_for(object(), None, actor=SYSTEM)
        self.assertIsInstance(reads, chat_tool.Databases)
        self.assertTrue(reads.private_ok)
