"""Save and check, and Check now, on a Postgres or MySQL connection (R830).

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_conn_database_check
"""

from unittest.mock import Mock, patch

from agentbuilder import api_workflow  # noqa: F401  (import order is the point)
from agentbuilder.api_workflow_connections import (
    _conn_row,
    update_connection,
    validate_connection,
)
from agentbuilder.api_workflow_schemas import ConnectionIn
from credentials_core import VALIDATED_AT, VALIDATION_ERROR

from .test_credwrite import _Base

CONFIG = {'engine': 'postgres', 'host': 'db.example', 'user': 'ro', 'database': 'app'}
WHY = 'could not reach the database named on the connection'


class DatabaseCheck(_Base):
    def setUp(self):
        super().setUp()
        self.request = Mock(user=self.user)
        self.row = self._conn(
            integration='database', name='prod-db', secrets={'password': 'pw'}, public=dict(CONFIG)
        )

    def _check(self, why=''):
        with patch('integrations.database.check.check', return_value=why) as asked:
            out = validate_connection(self.request, self.row.pk)
        self.row.refresh_from_db()
        return out, asked

    def _edit(self, **over):
        body = {'name': 'prod-db', 'secrets': {}, **over}
        update_connection(self.request, self.row.pk, ConnectionIn(integration='database', **body))
        self.row.refresh_from_db()

    def test_it_can_be_checked_and_reads_not_checked_until_it_is(self):
        self.assertEqual(
            {k: _conn_row(self.row)[k] for k in ('can_check', 'state')},
            {'can_check': True, 'state': 'unchecked'},
        )

    def test_an_answer_marks_the_row_working(self):
        out, asked = self._check()
        self.assertEqual(out['state'], 'valid')
        self.assertTrue(self.row.public_config[VALIDATED_AT])
        self.assertEqual(asked.call_args.args, (CONFIG, {'password': 'pw'}))

    def test_a_failure_is_kept_on_the_row_with_its_reason_and_its_settings(self):
        out, _ = self._check(WHY)
        self.assertEqual((out['state'], self.row.public_config[VALIDATION_ERROR]), ('invalid', WHY))
        self.assertEqual(self.row.secret_config, {'password': 'pw'})
        self.assertEqual(self.row.public_config['host'], 'db.example')
        self.assertEqual(self._check()[0]['state'], 'valid')

    def test_on_a_server_the_check_may_not_reach_a_private_address(self):
        for here in (True, False):
            with patch('devtools.local_box.on_this_computer', return_value=here):
                _, asked = self._check()
            self.assertEqual(asked.call_args.kwargs, {'private_ok': here})

    def test_changed_settings_drop_the_answer_and_a_new_name_keeps_it(self):
        self._check()
        self._edit(name='renamed', public_config=CONFIG)
        self.assertEqual(_conn_row(self.row)['state'], 'valid')
        for change in ({'host': 'other.example'}, {'verify_tls': 'true'}):
            self._check()
            self._edit(public_config={**CONFIG, **change})
            self.assertEqual(_conn_row(self.row)['state'], 'unchecked', change)

    def test_a_cleared_certificate_is_gone(self):
        self._edit(public_config={**CONFIG, 'verify_tls': 'true', 'ca_certificate': 'PEM'})
        self._edit(public_config={**CONFIG, 'verify_tls': 'false'})
        self.assertNotIn('ca_certificate', self.row.public_config)
