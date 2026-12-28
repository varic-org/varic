"""ONE RULE FOR "IS THIS CREDENTIAL USABLE", read by the run gate and by the screen.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_conn_state

The defect this file exists to keep dead (survey of 2026-09-08): cloud's `_validation_state`
read an UNSTAMPED connection as VALID and let the claim gate spend it, while the Integrations
screen read the same row as `unchecked` and told the user it was unverified. Two readers
disagreeing about one credential is precisely the defect the credential consolidation exists
to delete, arriving in the reader layer instead of the storage layer.

`credentials_core.state` is the classifier now, and BOTH sides read it: the gate through
`_validation_state`, the surface through the `state` field `_conn_row` serves. `OneRowOneAnswer`
walks every stamp shape a writer can produce and fails the moment the two answers part.

The other half is `can_check`. `POST /connections/{id}/validate/` refuses ~20 of the 23
catalog integrations one rung earlier than desktop does — `kind_for` returns None for anything
outside the registry — so those rows could be saved and never checked, while the surface
offered them a `Check now` that could only 400. `TheButtonIsOfferedOnlyWhereItWorks` pins the
served flag against the endpoint's own refusal, so the two cannot drift.
"""

from unittest.mock import Mock, patch

from ninja.errors import HttpError

# Imported via the parent, never directly: `api_workflow.py` binds the namespace and THEN
# imports the route modules, so importing a route module first re-enters it half-built.
from agentbuilder import api_workflow  # noqa: F401  (import order is the point)
from agentbuilder.api_workflow_connections import _conn_row, validate_connection
from agentbuilder.api_workflow_query import generate_query
from agentbuilder.api_workflow_schemas import GenerateQueryIn
from credentials_core import (
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    GITHUB,
    GITHUB_PAT,
    INVALID,
    STORED,
    UNCHECKED,
    VALID,
    VALIDATED_AT,
    VALIDATION_ERROR,
    Verdict,
    usable,
)
from devtools.api import _credential_status_out
from devtools.factories import project_connections

from .test_credwrite import _Base

_NOW = '2026-09-08T12:00:00+00:00'

#: Every shape a stamp writer can leave on a row, and what it means. The unstamped one is
#: the case the two readers disagreed about, and it is the commonest row in the product.
_SHAPES = [
    ({}, UNCHECKED),
    ({VALIDATED_AT: _NOW, VALIDATION_ERROR: ''}, VALID),
    ({VALIDATED_AT: None, VALIDATION_ERROR: 'GitHub rejected the token (HTTP 401).'}, INVALID),
    ({VALIDATED_AT: None, VALIDATION_ERROR: ''}, INVALID),
]


class OneRowOneAnswer(_Base):
    """The gate and the screen, asked about the same row, through their real paths."""

    def _request(self):
        request = Mock()
        request.user = self.user
        return request

    def test_neither_reader_can_say_something_the_other_would_not(self):
        for public, expected in _SHAPES:
            with self.subTest(public=public):
                # Cleared at the TOP: `subTest` swallows a failed assertion, so a trailing
                # delete never runs and the stale row — older, and therefore preferred —
                # would decide the next case.
                project_connections(self.project).delete()
                row = self._conn(secrets={'token': 'ghp_x'}, public=dict(public))
                served = _conn_row(row)
                gate = _credential_status_out(self.project)
                self.assertEqual(served['state'], expected)
                self.assertEqual(
                    gate.github_valid,
                    usable(served['state']),
                    'the run gate and the Integrations screen disagree about one credential '
                    f'— gate={gate.github_valid}, screen={served["state"]!r}',
                )

    def test_an_unstamped_row_is_usable_and_that_is_the_deliberate_answer(self):
        # Written down rather than assumed: R127 put this predicate on the claim gate, so
        # reading silence as failure is not a warning — it is every run refused, silently,
        # for every project whose credential nobody has asked about yet. Only a RECORDED
        # rejection refuses. `state.py`'s docstring carries the reasoning.
        row = self._conn(secrets={'token': 'ghp_x'})
        self.assertEqual(_conn_row(row)['state'], UNCHECKED)
        self.assertTrue(usable(UNCHECKED))
        self.assertTrue(_credential_status_out(self.project).github_valid)

    def test_a_recorded_rejection_stops_both_of_them(self):
        self._conn(
            secrets={'token': 'ghp_dead'},
            public={VALIDATED_AT: None, VALIDATION_ERROR: 'GitHub rejected the token.'},
        )
        self.assertFalse(_credential_status_out(self.project).github_valid)

    def test_the_screen_is_told_the_state_rather_than_left_to_read_the_stamps(self):
        # The field has to BE there. A surface that finds it missing falls back to
        # `unchecked`, which is a second opinion arriving quietly.
        row = self._conn(secrets={'token': 'ghp_x'}, public={VALIDATED_AT: _NOW})
        self.assertIn('state', _conn_row(row))
        self.assertIn('can_check', _conn_row(row))


class TheButtonIsOfferedOnlyWhereItWorks(_Base):
    """`can_check` is False exactly where `validate_connection` refuses."""

    def _request(self):
        request = Mock()
        request.user = self.user
        return request

    def _refuses(self, row):
        """Does the endpoint 400 for this row? Asked for real, minus the network.

        The two CHECKERS are replaced, never the dispatch: `patch.dict` swaps the values in
        `_CHECKER` and leaves its KEY SET alone, so `checkable` — which reads exactly that key
        set — answers what it always would. Patching `validate` itself to return None would
        have made every integration look uncheckable, which is the answer under test.
        """
        # TWO parameters, matching `_CHECKER`'s signature exactly — a uniform signature is what
        # keeps `_CHECKER` a table rather than a branch. A stub whose arity drifts from the seam
        # it fakes does not fail where it is wrong; it fails here, in a Django suite the
        # credentials_core change never ran. It has caught that twice.
        stubs = {
            GITHUB_PAT: lambda secret, repo: Verdict(True, ('repo',), ''),
            ANTHROPIC_API_KEY: lambda secret, repo: Verdict(True, None, ''),
        }
        try:
            with (
                patch.dict('credentials_core.validate._CHECKER', stubs),
                patch('integrations.database.check.check', return_value=''),
            ):
                validate_connection(self._request(), row.pk)
        except HttpError:
            return True
        return False

    def test_the_flag_and_the_endpoint_agree_for_every_integration_on_the_screen(self):
        # A sample spanning the three cases: a registry row with a checker, a registry row
        # whose kind has none on this plane, and the ~20 with no row at all.
        for integration, secrets in (
            (GITHUB, {'token': 'ghp_x'}),
            (ANTHROPIC, {'api_key': 'sk-ant'}),
            ('database', {'password': 'p'}),
            ('slack', {'bot_token': 'xoxb'}),
            ('sentry', {'dsn': 'https://x'}),
            ('aws', {'secret_access_key': 'k'}),
        ):
            with self.subTest(integration=integration):
                project_connections(self.project).delete()
                row = self._conn(integration=integration, name=integration, secrets=secrets)
                served = _conn_row(row)
                self.assertEqual(
                    served['can_check'],
                    not self._refuses(row),
                    f'{integration}: the surface is told the opposite of what the endpoint does',
                )

    def test_a_credential_nothing_can_ask_about_is_stored_and_never_pending(self):
        # The absorbing state, named. It is NOT `unchecked`: that promises a check that will
        # never arrive, which is a permanent amber warning beside a button that only 400s.
        row = self._conn(integration='sentry', name='sentry', secrets={'dsn': 'https://x'})
        served = _conn_row(row)
        self.assertEqual(served['state'], STORED)
        self.assertFalse(served['can_check'])
        self.assertTrue(usable(STORED), 'a credential we cannot check is refused a run')


class ADatabaseThatServedAQueryHasAnswered(_Base):
    """The second cloud path that had a vendor's answer and dropped it.

    Smart query connects to the customer's database with THIS row's secret and reads its
    schema. A database that served that introspection accepted these credentials — the same
    class of evidence Slack's OAuth exchange gives, so it is recorded without waiting for
    somebody to press Check now.
    """

    def _request(self):
        request = Mock()
        request.user = self.user
        return request

    def _generate(self, schema=None, boom=None):
        row = self._conn(integration='database', name='prod-db', secrets={'password': 'p'})
        introspect = Mock(side_effect=boom) if boom else Mock(return_value=schema or {'t': ['c']})
        with (
            patch('agentbuilder.integrations.db_live.LiveDatabaseBackend'),
            patch('agentbuilder.nl_query.introspect_schema', introspect),
            patch('agentbuilder.nl_query.generate_sql', return_value='SELECT 1'),
            patch('agentbuilder.run_builder._anthropic_key', return_value='sk-ant'),
        ):
            data = GenerateQueryIn(
                project_id=self.project.id, connection_id=row.pk, prompt='count rows'
            )
            try:
                generate_query(self._request(), data)
            except HttpError as exc:
                row.refresh_from_db()
                return row, exc
        row.refresh_from_db()
        return row, None

    def test_a_served_introspection_is_recorded_as_the_verdict_it_is(self):
        row, exc = self._generate()
        self.assertIsNone(exc)
        self.assertEqual(_conn_row(row)['state'], VALID)
        self.assertEqual(row.public_config[VALIDATION_ERROR], '')

    def test_a_failed_read_stamps_nothing_because_it_proves_nothing(self):
        # A schema read fails for reasons that have nothing to do with the credential — an
        # unreachable host, a permissions quirk, a driver. `validated_at: None` for that is a
        # refusal the database never made, and every reader treats it as a real failure.
        row, exc = self._generate(boom=RuntimeError('connection refused'))
        self.assertIsNotNone(exc)
        self.assertNotIn(VALIDATED_AT, row.public_config)
        self.assertEqual(_conn_row(row)['state'], UNCHECKED)


class CouldNotAskIsNotRefused(_Base):
    """A GitHub check that never reached GitHub says nothing about the token: the row goes
    back to not checked (usable), never to `invalid`, which refuses runs and reads
    "Rejected". Only an answer from GitHub -- a 401, a 403 -- is a refusal."""

    _STALE = {VALIDATED_AT: None, VALIDATION_ERROR: 'GitHub rejected the token (HTTP 401).'}

    def _checked(self, get, public=None):
        row = self._conn(secrets={'token': 'ghp_x'}, public=dict(public or {}))
        request = Mock()
        request.user = self.user
        with patch('httpx.get', get):
            served = validate_connection(request, row.pk)
        row.refresh_from_db()
        return row, served

    def test_check_now_with_github_unreachable_leaves_the_row_not_checked(self):
        import httpx

        for error in (httpx.ConnectError('no route'), httpx.ReadTimeout('slow')):
            with self.subTest(error=error):
                project_connections(self.project).delete()
                row, served = self._checked(Mock(side_effect=error), public=self._STALE)
                self.assertNotIn(VALIDATED_AT, row.public_config)
                self.assertNotIn(VALIDATION_ERROR, row.public_config)
                # The answer to THIS check says why it has no verdict.
                self.assertEqual((served['state'], served['unreached']), (UNCHECKED, True))
                self.assertTrue(usable(served['state']))
                self.assertEqual(
                    (_conn_row(row)['state'], _conn_row(row)['unreached']), (UNCHECKED, False)
                )

    def test_saving_a_token_with_github_unreachable_does_not_refuse_runs(self):
        import httpx

        from devtools.api import _revalidate_credential

        self._conn(secrets={'token': 'ghp_x'})
        self.project.repo_reachable, self.project.repo_check_error = False, 'was refused'
        self.project.save()
        self.assertFalse(_credential_status_out(self.project).github_valid)
        with patch('httpx.get', Mock(side_effect=httpx.ConnectError('no route'))):
            _revalidate_credential(self.project)
        self.project.refresh_from_db()
        self.assertIsNone(self.project.repo_checked_at)
        status = _credential_status_out(self.project)
        self.assertEqual((status.github_valid, status.last_validation_error), (True, ''))

    def test_an_answer_from_github_is_still_a_refusal(self):
        for code in (401, 403):
            with self.subTest(code=code):
                project_connections(self.project).delete()
                row, served = self._checked(Mock(return_value=Mock(status_code=code, headers={})))
                self.assertIsNone(row.public_config[VALIDATED_AT])
                self.assertTrue(row.public_config[VALIDATION_ERROR])
                self.assertEqual(served['unreached'], False)
                self.assertFalse(usable(served['state']))

    def test_a_row_stamped_before_this_rule_says_it_was_never_judged(self):
        # Rows written while a transport failure was stored as a refusal keep their stamp;
        # the served flag is how a surface tells them from a rejection.
        old = self._conn(
            secrets={'token': 'ghp_x'},
            public={VALIDATED_AT: None, VALIDATION_ERROR: 'Could not reach GitHub (ConnectError).'},
        )
        self.assertEqual((_conn_row(old)['state'], _conn_row(old)['unreached']), (INVALID, True))
