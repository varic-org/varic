"""The two things a credential surface has to be able to DO, on cloud (R293).

A conflict (two rows in one rung) is a project's own AI account's now: a workspace holds one
GitHub (R617), so the multi-row cases below are Anthropic rows.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_conn_actions

`POST /connections/{id}/validate/` and `POST /connections/{id}/resolve-conflict/`. Both are
prerequisites for the conflict card, and both own a property that a passing feature test
cannot see.

**Validation is PER ROW.** `POST /credentials/revalidate/` validates whatever the resolver
picked, which on a conflicted project is the winner — the record the user already believes
works. R293's promise is that the surface can say which token GitHub actually accepts, and
that needs the LOSER asked too. This endpoint is also the writer that drains `unchecked`:
`_validation_state` reads an unstamped connection as VALID, deliberately, because until now
no connection writer validated anything.

**`acts` deletes a second precedence.** `ConnectionRow` could not say which row the resolver
would spend, so the surface that has to NAME the acting credential reimplemented
`credentials_core.preference_key` in TypeScript — three rules, a second language, free to
re-derive on its own schedule the alphabetical-ordering bug the Python side already paid for.
`WhichRowActs` pins the field against the resolver itself, so the two cannot disagree.

**Resolution loses `was_effective` unless it is copied first.** R293: *"the record of what was
effective before the change survives on the connection"* — and adoption writes it on the
LOSING row, so choosing the other one destroys it at exactly the moment it is needed.
`TheRecordSurvivesTheDeletion` fails the moment the copy is dropped.
"""

from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from ninja.errors import HttpError

# Imported via the parent, never directly: `api_workflow.py` binds the namespace and THEN
# imports the route modules, so importing a route module first re-enters it half-built.
from agentbuilder import api_workflow  # noqa: F401  (import order is the point)
from agentbuilder.api_workflow_connections import (
    resolve_connection_conflict,
    validate_connection,
)
from agentbuilder.api_workflow_schemas import ResolveConflictIn
from agentbuilder.models import Connection
from credentials_core import (
    ADOPTED_FROM,
    ANTHROPIC,
    CONFLICT,
    CONFLICT_WINNER_ID,
    FROM_PROJECT_CREDENTIAL,
    GITHUB,
    TOKEN_SCOPES,
    VALIDATED_AT,
    VALIDATION_ERROR,
    WAS_EFFECTIVE,
    Verdict,
)

from ..factories import mkproject, project_connections
from .test_credwrite import _Base

WAS = {'workflows': 'connection', 'runs': 'credential'}


class _Actions(_Base):
    def _request(self, user=None):
        request = Mock()
        request.user = user or self.user
        return request

    def _validate(self, row, verdict, user=None):
        # A workspace's GitHub is asked through `devtools.github_probe`, everything else here.
        with (
            patch('agentbuilder.api_workflow_connections.validate', return_value=verdict) as asked,
            patch('devtools.github_probe.validate', new=asked),
        ):
            out = validate_connection(self._request(user), row.pk)
        row.refresh_from_db()
        return out, asked

    def _resolve(self, conn_id, winner_id, user=None):
        return resolve_connection_conflict(
            self._request(user), conn_id, ResolveConflictIn(winner_id=winner_id)
        )


class ValidatingOneRow(_Actions):
    def test_a_good_token_is_stamped_on_that_row(self):
        row = self._conn(secrets={'token': 'ghp_good'})
        self._validate(row, Verdict(True, ('repo',), ''))
        self.assertIsNotNone(row.public_config[VALIDATED_AT])
        self.assertEqual(row.public_config[VALIDATION_ERROR], '')
        self.assertEqual(row.public_config[TOKEN_SCOPES], ['repo'])

    def test_a_workspace_github_with_no_project_repo_is_proved_on_its_own_default_repo(self):
        self.project.github_repo = ''
        self.project.save()
        row = Connection(
            owner=self.user,
            project=None,
            workspace=self.project.workspace,
            integration=GITHUB,
            name='ws',
            public_config={'repo': 'acme/default'},
        )
        row.secret_config = {'token': 'ghp_good'}
        row.save()
        out, asked = self._validate(row, Verdict(True, ('repo',), ''))
        self.assertEqual(asked.call_args.kwargs['github_repo'], 'acme/default')
        self.assertFalse(out['unreached'])
        self.assertIsNotNone(row.public_config[VALIDATED_AT])

    def test_a_rejected_token_records_the_reason(self):
        row = self._conn(secrets={'token': 'ghp_dead'})
        self._validate(row, Verdict(False, (), 'GitHub rejected the token (HTTP 401).'))
        self.assertIsNone(row.public_config[VALIDATED_AT])
        self.assertEqual(
            row.public_config[VALIDATION_ERROR], 'GitHub rejected the token (HTTP 401).'
        )

    def test_a_check_that_never_reached_the_vendor_records_no_refusal(self):
        """A network failure is not the vendor rejecting the secret: the row goes back to
        not checked, the earlier refusal with it, and everything else on it stays."""
        row = self._conn(secrets={'token': 'ghp_x'})
        self._validate(row, Verdict(False, (), 'GitHub rejected the token (HTTP 401).'))
        out, _ = self._validate(
            row, Verdict(False, None, 'Could not validate (APIConnectionError).', unreached=True)
        )
        self.assertNotIn(VALIDATED_AT, row.public_config)
        self.assertNotIn(VALIDATION_ERROR, row.public_config)
        self.assertEqual(out['state'], 'unchecked')

    def test_the_rows_own_secret_is_the_one_asked_about(self):
        """The whole point. A conflicted project has two tokens; validating the row must ask
        the vendor about THAT row's, not about whatever the resolver would have picked."""
        winner = self._conn(integration=ANTHROPIC, name='mine', secrets={'api_key': 'ghp_winner'})
        loser = self._conn(
            integration=ANTHROPIC,
            name='adopted',
            secrets={'api_key': 'ghp_loser'},
            public={ADOPTED_FROM: FROM_PROJECT_CREDENTIAL, CONFLICT: True},
        )
        _, asked = self._validate(loser, Verdict(False, (), 'nope'))
        self.assertEqual(asked.call_args.args[1], 'ghp_loser')
        winner.refresh_from_db()
        self.assertNotIn(VALIDATED_AT, winner.public_config)

    def test_the_provenance_beside_it_is_untouched(self):
        row = self._conn(
            secrets={'token': 'ghp_good'},
            public={ADOPTED_FROM: FROM_PROJECT_CREDENTIAL, CONFLICT: True, CONFLICT_WINNER_ID: 9},
        )
        self._validate(row, Verdict(True, ('repo',), ''))
        self.assertEqual(row.public_config[ADOPTED_FROM], FROM_PROJECT_CREDENTIAL)
        self.assertEqual(row.public_config[CONFLICT_WINNER_ID], 9)

    def test_an_empty_row_is_a_recorded_failure_not_a_pass(self):
        # A row with no secret cannot act. Leaving it unstamped would leave it reading VALID
        # through the `unchecked` asymmetry this endpoint exists to drain.
        row = self._conn(secrets={})
        validate_connection(self._request(), row.pk)
        row.refresh_from_db()
        self.assertIsNone(row.public_config[VALIDATED_AT])
        self.assertTrue(row.public_config[VALIDATION_ERROR])

    def test_scopes_are_stamped_only_where_scopes_exist(self):
        # `token_scopes` is GitHub's. An Anthropic key has no such concept, and a `[]` there
        # would read as "we checked and it has none".
        row = self._conn(integration='anthropic', secrets={'api_key': 'sk-ant'})
        self._validate(row, Verdict(True, None, ''))
        self.assertNotIn(TOKEN_SCOPES, row.public_config)

    def test_an_integration_with_no_credential_is_refused(self):
        row = self._conn(integration='database', secrets={'password': 'p'})
        with self.assertRaises(HttpError):
            validate_connection(self._request(), row.pk)

    def test_another_tenants_row_is_not_found(self):
        stranger = User.objects.create_user('stranger', 's@test.com', 'pw')
        theirs = mkproject(owner=stranger, name='theirs')
        row = self._conn(project=theirs, secrets={'token': 'ghp_theirs'})
        with self.assertRaises(HttpError):
            validate_connection(self._request(), row.pk)


class TheRecordSurvivesTheDeletion(_Actions):
    """R293's `was_effective`, which is written on the LOSER and lost the moment it is
    deleted — unless the resolution copies it across first."""

    def _pair(self):
        winner = self._conn(integration=ANTHROPIC, name='mine', secrets={'api_key': 'ghp_winner'})
        loser = self._conn(
            integration=ANTHROPIC,
            name='GitHub (from Settings)',
            secrets={'api_key': 'ghp_loser'},
            public={
                ADOPTED_FROM: FROM_PROJECT_CREDENTIAL,
                CONFLICT: True,
                CONFLICT_WINNER_ID: winner.pk,
                WAS_EFFECTIVE: dict(WAS),
            },
        )
        return winner, loser

    def test_choosing_the_winner_carries_was_effective_onto_it(self):
        winner, loser = self._pair()
        out = self._resolve(loser.pk, winner.pk)
        winner.refresh_from_db()
        self.assertEqual(winner.public_config[WAS_EFFECTIVE], WAS)
        self.assertEqual(out['id'], winner.pk)

    def test_choosing_the_winner_deletes_the_loser(self):
        winner, loser = self._pair()
        self._resolve(loser.pk, winner.pk)
        self.assertFalse(Connection.objects.filter(pk=loser.pk).exists())

    def test_the_conflict_record_is_cleared_from_the_survivor(self):
        winner, loser = self._pair()
        self._resolve(loser.pk, winner.pk)
        winner.refresh_from_db()
        self.assertNotIn(CONFLICT, winner.public_config)
        self.assertNotIn(CONFLICT_WINNER_ID, winner.public_config)

    def test_choosing_the_other_one_keeps_its_own_record(self):
        """R293 offers a REAL choice — keep the winner, or switch. Switching keeps the
        adopted row, which already carries `was_effective`, and deletes the pre-existing one."""
        winner, loser = self._pair()
        self._resolve(loser.pk, loser.pk)
        loser.refresh_from_db()
        self.assertEqual(loser.public_config[WAS_EFFECTIVE], WAS)
        self.assertNotIn(CONFLICT, loser.public_config)
        self.assertFalse(Connection.objects.filter(pk=winner.pk).exists())

    def test_the_card_opens_from_either_side(self):
        winner, loser = self._pair()
        out = self._resolve(winner.pk, winner.pk)
        self.assertEqual(out['id'], winner.pk)
        self.assertFalse(Connection.objects.filter(pk=loser.pk).exists())

    def test_a_winner_outside_the_conflict_is_not_found(self):
        winner, loser = self._pair()
        bystander = self._conn(
            integration=ANTHROPIC, name='third', secrets={'api_key': 'ghp_third'}
        )
        with self.assertRaises(HttpError):
            self._resolve(loser.pk, bystander.pk)
        self.assertTrue(Connection.objects.filter(pk=loser.pk).exists())

    def test_another_tenants_row_can_never_be_named_as_the_winner(self):
        _, loser = self._pair()
        stranger = User.objects.create_user('stranger2', 's2@test.com', 'pw')
        theirs = self._conn(
            integration=ANTHROPIC, project=mkproject(owner=stranger, name='theirs2')
        )
        with self.assertRaises(HttpError):
            self._resolve(loser.pk, theirs.pk)
        self.assertTrue(Connection.objects.filter(pk=theirs.pk).exists())

    def test_a_row_with_no_conflict_is_not_found(self):
        row = self._conn(integration=ANTHROPIC, secrets={'api_key': 'ghp_lonely'})
        with self.assertRaises(HttpError):
            self._resolve(row.pk, row.pk)


class TheResolvedWinnerActs(_Actions):
    """The point of resolving: afterwards there is one record and it is the chosen one."""

    def test_the_survivor_is_what_resolves(self):
        from ..credresolve import resolved_anthropic

        winner = self._conn(integration=ANTHROPIC, name='mine', secrets={'api_key': 'ghp_winner'})
        loser = self._conn(
            integration=ANTHROPIC,
            name='GitHub (from Settings)',
            secrets={'api_key': 'ghp_loser'},
            public={
                ADOPTED_FROM: FROM_PROJECT_CREDENTIAL,
                CONFLICT: True,
                CONFLICT_WINNER_ID: winner.pk,
                WAS_EFFECTIVE: dict(WAS),
            },
        )
        self._resolve(loser.pk, loser.pk)
        self.assertEqual(resolved_anthropic(self.project).value, 'ghp_loser')
        self.assertEqual(project_connections(self.project).filter(integration=ANTHROPIC).count(), 1)


class WhichRowActs(_Actions):
    """`acts` is served so nobody derives it again.

    Every case here is one a re-derivation gets wrong in a different way, and the sharpest is
    the first: `Connection.Meta.ordering` is `['integration', 'name']`, so anything reading
    preference off the LISTING order decides which token acts by what the row is called — and
    a rename silently changes the credential. That bug was fixed once in `credresolve/store.py`
    already; this is what stops the wire contract from reintroducing it.
    """

    def _listed(self, integration=ANTHROPIC):
        self.client.force_login(self.user)
        resp = self.client.get(
            f'/api/agent/workflow/connections/?project_id={self.project.id}'
            f'&integration={integration}'
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        return {row['id']: row['acts'] for row in resp.json()}

    def _adopted(self, name='GitHub (from Settings)', winner_id=None):
        public = {ADOPTED_FROM: FROM_PROJECT_CREDENTIAL}
        if winner_id is not None:
            public.update({CONFLICT: True, CONFLICT_WINNER_ID: winner_id})
        return self._conn(
            integration=ANTHROPIC, name=name, secrets={'api_key': 'ghp_adopted'}, public=public
        )

    def test_the_oldest_row_acts_not_the_alphabetically_first(self):
        """THE mutation guard. Two rows the user made: age decides, never the name."""
        older = self._conn(integration=ANTHROPIC, name='Zed', secrets={'api_key': 'ghp_older'})
        newer = self._conn(integration=ANTHROPIC, name='Alpha', secrets={'api_key': 'ghp_newer'})
        acts = self._listed()
        self.assertTrue(acts[older.pk])
        self.assertFalse(acts[newer.pk])

    def test_a_row_the_user_made_beats_a_row_the_backfill_made(self):
        """Even though the backfill's row is OLDER. Intent beats age between a migration
        artifact and a deliberate act, which is `preference_key`'s second rung."""
        adopted = self._adopted()
        mine = self._conn(integration=ANTHROPIC, name='My GitHub', secrets={'api_key': 'ghp_mine'})
        acts = self._listed()
        self.assertTrue(acts[mine.pk])
        self.assertFalse(acts[adopted.pk])

    def test_a_conflicted_project_reports_the_recorded_winner(self):
        winner = self._conn(
            integration=ANTHROPIC, name='zzz-last-alphabetically', secrets={'api_key': 'ghp_winner'}
        )
        loser = self._adopted(winner_id=winner.pk)
        acts = self._listed()
        self.assertTrue(acts[winner.pk])
        self.assertFalse(acts[loser.pk])

    def test_the_recorded_winner_outranks_every_other_rung(self):
        """Isolates rung 1. Here the recorded winner is the ADOPTED row, so both age and the
        user-made rung would pick the other one — only the record can produce this answer."""
        adopted = self._adopted()
        mine = self._conn(integration=ANTHROPIC, name='My GitHub', secrets={'api_key': 'ghp_mine'})
        mine.public_config = {CONFLICT: True, CONFLICT_WINNER_ID: adopted.pk}
        mine.save()
        acts = self._listed()
        self.assertTrue(acts[adopted.pk])
        self.assertFalse(acts[mine.pk])

    def test_acts_is_what_the_resolver_actually_spends(self):
        """The assertion the field exists for. A surface that names the acting credential must
        name the one the runner bills to, and the only way to keep that true is to compute it
        from the resolver's own function."""
        from ..credresolve import resolved_anthropic

        self._adopted()
        mine = self._conn(integration=ANTHROPIC, name='My GitHub', secrets={'api_key': 'ghp_mine'})
        acting = [pk for pk, yes in self._listed().items() if yes]
        self.assertEqual(acting, [mine.pk])
        self.assertEqual(resolved_anthropic(self.project).connection_id, str(mine.pk))

    def test_each_integration_answers_independently(self):
        gh = self._conn(name='gh', secrets={'token': 'ghp_own'})
        anth = self._conn(integration='anthropic', name='an', secrets={'api_key': 'sk-ant'})
        self.assertTrue(self._listed(GITHUB)[gh.pk])
        self.assertTrue(self._listed()[anth.pk])

    def test_a_single_row_project_acts(self):
        only = self._conn(integration=ANTHROPIC, secrets={'api_key': 'ghp_only'})
        self.assertTrue(self._listed()[only.pk])

    def test_the_single_row_writers_answer_too(self):
        """`create` / `update` / `validate` / `resolve-conflict` all return ONE row and so
        have no group in hand. They re-read it: a wrong `acts` is worse than an extra query."""
        self._adopted()
        mine = self._conn(integration=ANTHROPIC, name='My GitHub', secrets={'api_key': 'ghp_mine'})
        out, _ = self._validate(mine, Verdict(True, ('repo',), ''))
        self.assertTrue(out['acts'])

    def test_the_survivor_of_a_resolution_is_reported_as_acting(self):
        winner = self._conn(integration=ANTHROPIC, name='mine', secrets={'api_key': 'ghp_winner'})
        loser = self._adopted(winner_id=winner.pk)
        # The user switches TO the adopted row; it is the only row left, so it must act.
        self.assertTrue(self._resolve(loser.pk, loser.pk)['acts'])
