"""Turning a connection OFF, on cloud — the route, the resolver, the served row.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_conn_enabled

The local twin is `orchestrator.tests.test_conn_enabled`; the cross-plane shape is the point,
so the same properties are asserted on both sides.

**`enabled` is a SECOND AXIS, not another state.** A turned-off connection is still perfectly
valid — folding "off" into the state vocabulary would make turning it back on mean "turn it on
and find out". So `state` is untouched by a toggle and `enabled` rides beside it.

**The promise is kept at the RESOLVER, not at the button.** If the only thing stopping a run
from spending a turned-off connection were that the UI does not offer it, turn-off would be a
lie: every non-UI caller — the webhook path, the runner credential endpoint, a step naming a
connection id — reaches the secret through `credentials_core.resolve`, which is where the
disabled view is dropped, above every rung.

**The toggle has its OWN route, and that is the design.** A field on `ConnectionIn` would have
been fewer lines and is wrong twice: `PUT` replaces the vendor config, so a toggle would have
to resend a host and a port it does not hold, and a form save that omitted the field would
default it back to True — a user's turn-off silently undone by renaming the row.
"""

from unittest.mock import Mock, patch

# Imported via the parent, never directly: `api_workflow.py` binds the namespace and THEN
# imports the route modules, so importing a route module first re-enters it half-built.
from agentbuilder import api_workflow  # noqa: F401  (import order is the point)
from agentbuilder.api_workflow_connections import (
    list_connections,
    set_connection_enabled,
    update_connection,
)
from agentbuilder.api_workflow_schemas import ConnectionIn, SetEnabledIn
from credentials_core import GITHUB, resolve

from ..credresolve import DjangoCredentialStore
from .test_credwrite import _Base


class _Enabled(_Base):
    def _request(self, user=None):
        request = Mock()
        request.user = user or self.user
        return request

    def _toggle(self, row, enabled):
        return set_connection_enabled(self._request(), row.pk, SetEnabledIn(enabled=enabled))

    def _team_conn(self, **kw):
        """An integration row as the product holds it: the workspace's (no project rung)."""
        row = self._conn(**kw)
        row.project, row.workspace = None, self.project.workspace
        row.save(update_fields=['project', 'workspace'])
        return row

    def _served(self, row):
        rows = list_connections(self._request(), self.project.id)
        return next(r for r in rows if r['id'] == row.pk)

    def _token(self, **kw):
        got = resolve(
            DjangoCredentialStore(None, self.project.workspace),
            self.project,
            GITHUB,
            self.project.execution_mode,
            **kw,
        )
        return got.value if got else None


class TheRouteWritesOnlyTheFlag(_Enabled):
    def test_a_new_connection_starts_ON(self):
        self.assertTrue(self._conn(secrets={'token': 'ghp_own'}).enabled)
        self.assertIs(self._served(self._rows()[0])['enabled'], True)

    def test_the_route_turns_it_off_and_back_on(self):
        row = self._conn(secrets={'token': 'ghp_own'})
        self.assertIs(self._toggle(row, False)['enabled'], False)
        row.refresh_from_db()
        self.assertFalse(row.enabled, 'the flag did not reach the column')
        self.assertIs(self._toggle(row, True)['enabled'], True)

    def test_turning_off_keeps_the_secret_the_address_and_the_stamps(self):
        """The whole difference between this and DELETE. If a turn-off cost the secret there
        would be no reason to offer it — the user would remove and re-paste instead."""
        row = self._conn(secrets={'token': 'ghp_precious'}, public={'repo': 'acme/app'})
        self._toggle(row, False)
        row.refresh_from_db()
        self.assertEqual(row.secret_config, {'token': 'ghp_precious'})
        self.assertEqual(row.public_config, {'repo': 'acme/app'})

    def test_a_form_save_cannot_turn_it_back_on(self):
        """The reason the toggle is its own route. `PUT` is the editor, it does not carry
        `enabled`, and a default-True field on `ConnectionIn` would re-enable the row every
        time somebody renamed it."""
        row = self._conn(secrets={'token': 'ghp_own'})
        self._toggle(row, False)
        update_connection(
            self._request(),
            row.pk,
            ConnectionIn(
                project_id=self.project.id,
                integration=GITHUB,
                name='renamed',
                public_config={},
                secrets={},
            ),
        )
        row.refresh_from_db()
        self.assertEqual(row.name, 'renamed')
        self.assertFalse(
            row.enabled,
            'renaming a connection turned it back on — the exact silent re-enable the '
            'dedicated route exists to make impossible',
        )

    def test_the_state_vocabulary_is_untouched_by_a_toggle(self):
        """A second axis. A disabled row keeps whatever verdict it had, because turning
        something off says nothing about whether its secret works."""
        row = self._conn(secrets={'token': 'ghp_own'})
        before = self._served(row)['state']
        self._toggle(row, False)
        self.assertEqual(self._served(row)['state'], before)


class NoDirectLookupSpendsATurnedOffRow(_Enabled):
    """The resolver is not the only door, and this is the half that would have been missed.

    `credentials_core.resolve` governs GitHub and Anthropic. **Slack and database connections
    have no registry row at all**, so the resolver never sees them — the workflow engine reads
    those rows STRAIGHT out of the table by project or by id. A user who switched Slack off and
    then watched a run post to their channel would be right to call the switch decorative.

    Five lookups spend a secret without going through `resolve`; four of them are distinct
    enough to pin, and the fifth (the Slack REPLY node) is the same queryset as
    `_run_slack_connection` one method away.
    """

    def test_the_run_slack_connection_helper_skips_a_turned_off_row(self):
        from agentbuilder.tasks_slack import _run_slack_connection

        slack = self._team_conn(integration='slack', name='acme', secrets={'bot_token': 'xoxb-x'})
        run = Mock()
        run.project = self.project
        self.assertIsNotNone(_run_slack_connection(run))
        self._toggle(slack, False)
        self.assertIsNone(
            _run_slack_connection(run),
            'an approval reply would still be posted with a turned-off Slack token',
        )

    def test_the_mention_router_ignores_a_turned_off_workspace(self):
        from agentbuilder.tasks_slack import _resolve_slack_connection

        slack = self._team_conn(
            integration='slack',
            name='acme',
            secrets={'bot_token': 'xoxb-x'},
            public={'team_id': 'T01'},
        )
        self.assertIsNotNone(_resolve_slack_connection('T01', 'C1'))
        self._toggle(slack, False)
        self.assertIsNone(
            _resolve_slack_connection('T01', 'C1'),
            'an @mention would still start a run on a turned-off workspace',
        )

    def test_a_query_node_naming_a_turned_off_database_REFUSES_by_name(self):
        """It must fail with a sentence, not fall through to another database and not raise a
        DoesNotExist traceback: the node named THIS connection. A `DatabaseError` carrying the
        shared executor's sentence (`integrations.database.nodes`), which the node turns into a
        NodeFailure(kind='infra') — the same words the desktop plane fails by.

        The SAME resolver, after the toggle: a run's later nodes must see a turn-off made
        while the run is going, so the resolver may not cache (bughunter F4, live run 40)."""
        from agentbuilder.run_builder import _connection_resolver
        from integrations.database import nodes as db_nodes
        from integrations.database.errors import DatabaseError

        db = self._conn(integration='database', name='prod-db', secrets={'password': 'x'})
        resolve_conn = _connection_resolver(self.project)
        self.assertIsNotNone(resolve_conn(db.pk))
        self._toggle(db, False)
        with self.assertRaises(DatabaseError) as caught:
            resolve_conn(db.pk)
        self.assertEqual(str(caught.exception), db_nodes.MISSING_OR_OFF)

    def test_a_query_node_naming_a_connection_that_is_not_a_database_REFUSES_by_name(self):
        from agentbuilder.run_builder import _connection_resolver
        from integrations.database import nodes as db_nodes
        from integrations.database.errors import DatabaseError

        gh = self._conn(secrets={'token': 'ghp_own'})
        with self.assertRaises(DatabaseError) as caught:
            _connection_resolver(self.project)(gh.pk)
        self.assertEqual(str(caught.exception), db_nodes.NOT_A_DATABASE)

    def test_a_query_node_naming_a_mysql_row_reaches_the_mysql_engine(self):
        """The resolver hands the row to the shared backend, and the engine the row's
        `engine` names is the file that dials (R385). PyMySQL is faked at the engine file's
        own seam: the fake being dialled with the row's host and its stored secret is the
        proof, on this plane as on the desktop."""
        from agentbuilder.run_builder import _connection_resolver
        from integrations.database import _fakes, mysql

        db = self._conn(
            integration='database',
            name='my-db',
            secrets={'password': 'x'},
            public={'engine': 'mysql', 'host': 'db.example', 'port': '3306', 'database': 'app'},
        )
        driver = _fakes.FakeMySQL(_fakes.Conn(_fakes.Cursor()))
        with patch.object(mysql, '_driver', lambda: driver), _fakes.resolving():
            rows = _connection_resolver(self.project)(db.pk).run_sql('select 1')
        self.assertEqual(rows, _fakes.ROWS)
        kw = driver.connect_kwargs
        # A server dials the address it judged (R824), not the name.
        self.assertEqual(
            (kw['host'], kw['port'], kw['password']), (_fakes.PUBLIC_ADDRESS, 3306, 'x')
        )

    def test_a_query_node_naming_an_engine_no_file_serves_REFUSES_by_sentence(self):
        from agentbuilder.run_builder import _connection_resolver
        from integrations.database.errors import DatabaseError

        db = self._conn(
            integration='database',
            name='ora',
            secrets={'password': 'x'},
            public={'engine': 'oracle', 'host': 'db.example'},
        )
        with self.assertRaises(DatabaseError) as caught:
            _connection_resolver(self.project)(db.pk).run_sql('select 1')
        self.assertEqual(
            str(caught.exception), "engine 'oracle' is not supported yet (MySQL / Postgres only)"
        )

    def test_the_github_action_node_refuses_rather_than_acting_as_somebody_else(self):
        from agentbuilder.exec_action import ActionExec

        gh = self._team_conn(secrets={'token': 'ghp_own'})
        # `github` is the connector factory the node calls AFTER it has an id; `_conn_id` is
        # the lookup under test and never touches it.
        exec_ = ActionExec(self.project, lambda cid=None, **kw: None)
        self.assertEqual(exec_._conn_id('a comment'), str(gh.pk))
        self._toggle(gh, False)
        with self.assertRaises(ValueError) as caught:
            exec_._conn_id('a comment')
        self.assertIn('turned on', str(caught.exception))


class ATurnedOffConnectionIsNeverSpent(_Enabled):
    def test_the_resolver_refuses_a_project_whose_only_connection_is_off(self):
        row = self._conn(secrets={'token': 'ghp_own'})
        self.assertEqual(self._token(), 'ghp_own')
        self._toggle(row, False)
        self.assertIsNone(self._token(), 'a run would still spend a connection the user turned off')

    def test_an_explicitly_named_disabled_connection_refuses(self):
        """Rung 1 is filtered too, and the refusal is the point: a step that names a row the
        user switched off must fail loudly rather than silently act as somebody else."""
        row = self._conn(secrets={'token': 'ghp_own'})
        self._toggle(row, False)
        self.assertIsNone(self._token(connection_id=str(row.pk)))

    def test_a_turned_off_row_is_not_reported_as_the_one_acting(self):
        """`acts` and the resolver must not disagree — the screen would grey a row out and
        label it the credential being spent in the same breath. A workspace holds one GitHub
        (R617), so nothing takes over from it."""
        only = self._conn(name='only', secrets={'token': 'ghp_first'})
        self._toggle(only, False)
        self.assertIs(self._served(only)['acts'], False)
