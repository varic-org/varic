"""Add database → MongoDB: Save and check runs the hosted check, and only a passed one is saved.

Run:
    SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_conn_hosted

Hermetic: `MongoDB.check` is patched (its own probe is `integrations.hosted.tests`).
"""

import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from agentbuilder.models import Connection
from integrations.hosted import HostedNotInstalled, mongodb

from ..factories import mkproject

CONNECTIONS = '/api/agent/workflow/connections/'
URI = 'mongodb://ro:hunter2@db.example:27017/shop'
PASSED = {'refusal': '', 'no_access_control': False, 'hosts': 'db.example:27017'}
CAN_WRITE = mongodb.CAN_WRITE.format(actions='insert, update, remove', where='shop')


@override_settings(BOX_RPC_TRANSPORT='redis')  # the cloud plane, on either test lane
class SaveAndCheckMongoDB(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('mongo_user', 'mongo@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)

    def _send(self, public=None, secrets=None, conn_id=None, answer=PASSED, raises=None):
        # byte for byte what `writeConnection` sends for the MongoDB card
        body = {
            'project_id': self.project.id,
            'integration': 'mongodb',
            'name': 'orders',
            'public_config': {'hosted': 'mongodb', 'read_only': 'true', **(public or {})},
            'secrets': {'connection_string': URI} if secrets is None else secrets,
        }
        check = mock.patch.object(mongodb.HOSTED, 'check', return_value=answer, side_effect=raises)
        with check as called:
            send = self.client.put if conn_id else self.client.post
            r = send(
                f'{CONNECTIONS}{conn_id}/' if conn_id else CONNECTIONS,
                data=json.dumps(body),
                content_type='application/json',
            )
        return r, called

    def test_a_read_user_is_saved_checked_and_read_only(self):
        r, called = self._send(public={'hosts': 'forged', 'no_access_control': True})
        self.assertEqual(r.status_code, 200, r.content)
        called.assert_called_once_with(URI, True, False)
        row = r.json()
        cfg = row['public_config']
        self.assertEqual(cfg['hosted'], 'mongodb')
        self.assertIs(cfg['read_only'], True)
        self.assertEqual(cfg['hosts'], 'db.example:27017')  # the check's, never the form's
        self.assertIs(cfg['no_access_control'], False)
        self.assertEqual(row['state'], 'valid')
        self.assertNotIn('hunter2', json.dumps(row))
        stored = Connection.objects.get(id=row['id'])
        self.assertEqual(stored.secret_config, {'connection_string': URI})

    def test_a_user_that_can_write_is_refused_with_the_sentence_and_nothing_saved(self):
        refused = {'refusal': CAN_WRITE, 'no_access_control': False, 'hosts': ''}
        r, _ = self._send(answer=refused)
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(
            r.json()['detail'],
            'This user can change data (insert, update, remove on shop). '
            'Use a read-only user, or untick Read only.',
        )
        self.assertFalse(Connection.objects.filter(integration='mongodb').exists())

    def test_not_installed_is_its_own_status_for_the_desktop_to_download_on(self):
        r, _ = self._send(raises=HostedNotInstalled('MongoDB is not installed here yet'))
        self.assertEqual(r.status_code, 424, r.content)
        self.assertEqual(r.json()['detail'], 'MongoDB is not installed here yet')
        self.assertFalse(Connection.objects.filter(integration='mongodb').exists())

    @override_settings(BOX_RPC_TRANSPORT='inproc')
    def test_a_private_address_is_allowed_only_on_this_computer(self):
        _, called = self._send()
        called.assert_called_once_with(URI, True, True)

    def test_unticked_read_only_is_checked_and_kept_as_false(self):
        r, called = self._send(public={'read_only': 'false'})
        called.assert_called_once_with(URI, False, False)
        self.assertIs(r.json()['public_config']['read_only'], False)

    def test_a_server_with_no_sign_in_is_saved_and_says_so(self):
        r, _ = self._send(answer={**PASSED, 'no_access_control': True})
        self.assertIs(r.json()['public_config']['no_access_control'], True)

    def test_no_connection_string_is_refused_before_any_check(self):
        r, called = self._send(secrets={})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn('Connection string is required', r.json()['detail'])
        called.assert_not_called()

    def test_an_edit_with_a_blank_secret_checks_the_stored_one_again(self):
        r, _ = self._send()
        conn_id = r.json()['id']
        refused = {'refusal': CAN_WRITE, 'no_access_control': False, 'hosts': ''}
        r, called = self._send(secrets={'connection_string': ''}, conn_id=conn_id, answer=refused)
        self.assertEqual(r.status_code, 422, r.content)
        called.assert_called_once_with(URI, True, False)
        self.assertIs(Connection.objects.get(id=conn_id).public_config['read_only'], True)
