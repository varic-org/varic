"""Editing a connection must not erase the state the product keeps beside it.

`PUT /connections/{id}/` merges `secret_config` — carefully, with a comment saying why a
blank must not clobber a stored secret. It REPLACED `public_config` wholesale, and that was
harmless for as long as `public_config` held only `{repo}`: the editor sends every field it
knows, so a full replace was a full round-trip.

Consolidation put load-bearing state in there that no editor will ever send back:

  * `adopted_from` — how `undo()` finds the rows the backfill made, and how `preference_key`
    tells a migration artifact from a row a human created.
  * `conflict_winner_id` — rung 1 of `preference_key`. Dropping it does not raise. It
    silently returns preference to creation order, and the credential the user was told had
    LOST starts acting again (R293).
  * `was_effective` — R293's answer to "which key was billing last week", which is
    unanswerable the moment it is gone.
  * `validated_at` / `token_scopes` / `validation_error` — what the claim gate reads.

So a user opening an adopted GitHub connection and pressing Save would have wiped the
conflict record, the resolver's winner, and every validation stamp, with no error and nothing
in the UI to show it. The asymmetry is the tell: someone thought hard about not clobbering
secrets, and `public_config` was a plain dict at the time.

**The stamps are the one key group that must NOT survive a Save that replaces the secret.**
Preserving them unconditionally was the same silent lie pointed the other way: the verdict
describes one string of bytes, so a row that keeps `validated_at` across a rotation tells the
claim gate a token nobody ever checked is good, and a row that keeps `validation_error` holds
a working token back behind a failure that is no longer about it. `ReplacingTheSecret` tests
both directions, and pins the two things that must NOT count as a replacement — a blank field
(which means "keep what is stored") and a re-save of the same value.
"""

from unittest.mock import Mock

from ninja.errors import HttpError

# Imported via the parent, never directly: `api_workflow.py` binds the namespace and THEN
# imports the route modules, so importing a route module first re-enters it half-built. The
# module's own docstring says so; this is that constraint, obeyed.
from agentbuilder import api_workflow  # noqa: F401  (import order is the point)
from agentbuilder.api_workflow_connections import update_connection
from agentbuilder.api_workflow_schemas import ConnectionIn
from agentbuilder.models import Connection
from credentials_core import (
    ADOPTED_FROM,
    CONFLICT,
    CONFLICT_WINNER_ID,
    FROM_PROJECT_CREDENTIAL,
    GITHUB,
    REPO,
    TOKEN_SCOPES,
    VALIDATED_AT,
    VALIDATION_ERROR,
    WAS_EFFECTIVE,
)

from .test_credwrite import _Base


class EditingAConnectionKeepsItsProvenance(_Base):
    def _adopted_row(self):
        row = Connection(
            owner=self.project.owner,
            workspace=self.project.workspace,
            integration=GITHUB,
            name='GitHub (from Settings)',
        )
        row.public_config = {
            ADOPTED_FROM: FROM_PROJECT_CREDENTIAL,
            CONFLICT: True,
            CONFLICT_WINNER_ID: 4242,
            WAS_EFFECTIVE: {'workflows': 'connection', 'runs': 'credential'},
            VALIDATED_AT: '2026-09-07T00:00:00Z',
            TOKEN_SCOPES: ['repo'],
            REPO: 'acme/widgets',
        }
        row.secret_config = {'token': 'ghp_original'}
        row.save()
        return row

    def _put(self, row, public_config, secrets=None):
        request = Mock()
        request.user = self.project.owner
        update_connection(
            request,
            row.pk,
            ConnectionIn(
                project_id=self.project.id,
                integration=row.integration,
                name=row.name,
                public_config=public_config,
                secrets=secrets or {},
            ),
        )
        row.refresh_from_db()
        return row

    def test_saving_the_form_does_not_erase_the_conflict_record(self):
        """The editor sends `{repo}`. Everything else must survive."""
        row = self._adopted_row()
        row = self._put(row, {REPO: 'acme/widgets'})
        cfg = row.public_config
        self.assertEqual(cfg[ADOPTED_FROM], FROM_PROJECT_CREDENTIAL)
        self.assertIs(cfg[CONFLICT], True)
        self.assertEqual(cfg[CONFLICT_WINNER_ID], 4242)
        self.assertEqual(cfg[WAS_EFFECTIVE], {'workflows': 'connection', 'runs': 'credential'})

    def test_saving_the_form_does_not_erase_the_validation_stamps(self):
        row = self._adopted_row()
        row = self._put(row, {REPO: 'acme/widgets'})
        self.assertEqual(row.public_config[VALIDATED_AT], '2026-09-07T00:00:00Z')
        self.assertEqual(row.public_config[TOKEN_SCOPES], ['repo'])

    def test_a_field_the_user_really_did_edit_still_changes(self):
        """Preservation must not become immutability — `repo` is the user's to change."""
        row = self._adopted_row()
        row = self._put(row, {REPO: 'acme/other'})
        self.assertEqual(row.public_config[REPO], 'acme/other')

    def test_an_ordinary_connection_is_unaffected(self):
        """A row with no reserved keys round-trips exactly as before."""
        row = Connection.objects.create(
            owner=self.project.owner, project=self.project, integration='database', name='prod-db'
        )
        row.public_config = {'host': 'db.example.com'}
        row.save()
        row = self._put(row, {'host': 'db2.example.com'})
        self.assertEqual(row.public_config, {'host': 'db2.example.com'})

    def test_the_secret_still_survives_a_blank(self):
        """The behaviour that was already right must stay right."""
        row = self._adopted_row()
        row = self._put(row, {REPO: 'acme/widgets'}, secrets={'token': ''})
        self.assertEqual(row.secret_config['token'], 'ghp_original')

    def test_a_sign_in_survives_a_rename(self):
        """`auth` and `oauth` are written by the sign-in callback; the form never sends them,
        and a rename must not turn a signed-in row back into a header row."""
        url = 'https://mcp.sentry.dev/mcp'
        signed = {'issuer': 'https://mcp.sentry.dev', 'connected_by_name': 'Asha'}
        row = Connection(owner=self.project.owner, project=self.project, integration='http',
                         name='Sentry')  # fmt: skip
        row.public_config = {'transport': 'http', 'url': url, 'auth': 'oauth', 'oauth': signed}
        row.secret_config = {'oauth': {'access_token': 'acc', 'refresh_token': 'ref'}}
        row.save()
        row = self._put(row, {'transport': 'http', 'url': url, 'auth': 'headers', 'oauth': {}})
        self.assertEqual(row.public_config['auth'], 'oauth')
        self.assertEqual(row.public_config['oauth'], signed)
        self.assertEqual(row.secret_config['oauth']['refresh_token'], 'ref')


class ReplacingTheSecretRetiresItsVerdict(_Base):
    """A stamp is about the bytes, not about the row.

    Everything else `PUBLIC_CONFIG_KEYS` preserves stays true of the connection whichever token
    it holds — where it was adopted from, which conflict it belongs to, what was billing last
    week. The three validation keys are the vendor's answer about one specific secret, so the
    moment that secret is replaced they describe something the row no longer has.

    Nothing here stamps a replacement. `unchecked` is the honest state and
    `POST /connections/{id}/validate/` is the writer that leaves it; guessing a verdict from an
    editor request would be inventing a vendor answer nobody asked for.
    """

    _STAMPED = {
        ADOPTED_FROM: FROM_PROJECT_CREDENTIAL,
        CONFLICT: True,
        CONFLICT_WINNER_ID: 4242,
        WAS_EFFECTIVE: {'workflows': 'connection', 'runs': 'credential'},
        VALIDATED_AT: '2026-09-07T00:00:00Z',
        TOKEN_SCOPES: ['repo'],
        REPO: 'acme/widgets',
    }

    def _row(self, public_config=None, token='ghp_original'):
        row = Connection(
            owner=self.project.owner,
            workspace=self.project.workspace,
            integration=GITHUB,
            name='GitHub (from Settings)',
        )
        row.public_config = dict(public_config or self._STAMPED)
        row.secret_config = {'token': token}
        row.save()
        return row

    def _put(self, row, secrets):
        request = Mock()
        request.user = self.project.owner
        update_connection(
            request,
            row.pk,
            ConnectionIn(
                project_id=self.project.id,
                integration=row.integration,
                name=row.name,
                public_config={REPO: 'acme/widgets'},
                secrets=secrets,
            ),
        )
        row.refresh_from_db()
        return row

    def test_a_new_token_leaves_the_row_unchecked(self):
        """The dangerous direction: the stamp said valid, and the token it described is gone."""
        row = self._put(self._row(), {'token': 'ghp_rotated'})
        self.assertEqual(row.secret_config['token'], 'ghp_rotated')
        self.assertNotIn(VALIDATED_AT, row.public_config)
        self.assertNotIn(TOKEN_SCOPES, row.public_config)
        self.assertNotIn(VALIDATION_ERROR, row.public_config)

    def test_a_new_token_is_not_held_back_by_the_old_ones_failure(self):
        """The other direction, and the one a user hits: they are replacing the token BECAUSE
        the old one failed. A kept `validation_error` refuses the new one until something
        else happens to revalidate it."""
        row = self._row(
            {
                **self._STAMPED,
                VALIDATED_AT: None,
                VALIDATION_ERROR: 'GitHub rejected the token (HTTP 401).',
            }
        )
        row = self._put(row, {'token': 'ghp_good'})
        self.assertNotIn(VALIDATION_ERROR, row.public_config)
        self.assertNotIn(VALIDATED_AT, row.public_config)

    def test_the_rest_of_the_reserved_state_still_survives(self):
        """Only the verdict goes. Provenance and the conflict record describe the ROW."""
        row = self._put(self._row(), {'token': 'ghp_rotated'})
        self.assertEqual(row.public_config[ADOPTED_FROM], FROM_PROJECT_CREDENTIAL)
        self.assertEqual(row.public_config[CONFLICT_WINNER_ID], 4242)
        self.assertEqual(row.public_config[WAS_EFFECTIVE]['runs'], 'credential')
        self.assertEqual(row.public_config[REPO], 'acme/widgets')

    def test_a_blank_field_is_not_a_replacement(self):
        """Blank means "keep the stored secret" everywhere in this codebase, so it changes
        nothing and must not retire a verdict that is still about the stored bytes."""
        row = self._put(self._row(), {'token': ''})
        self.assertEqual(row.secret_config['token'], 'ghp_original')
        self.assertEqual(row.public_config[VALIDATED_AT], '2026-09-07T00:00:00Z')
        self.assertEqual(row.public_config[TOKEN_SCOPES], ['repo'])

    def test_resaving_the_same_secret_is_not_a_replacement(self):
        """A Save with the field refilled identically — the UI can send it — is a no-op on the
        secret, so it is a no-op on the verdict too."""
        row = self._put(self._row(), {'token': 'ghp_original'})
        self.assertEqual(row.public_config[VALIDATED_AT], '2026-09-07T00:00:00Z')

    def test_a_second_secret_key_replaced_retires_the_verdict_too(self):
        """The comparison is per key over everything provided, not a check of one blessed
        field: any secret this row holds can be the one the verdict was about."""
        row = self._row({VALIDATED_AT: '2026-09-07T00:00:00Z'})
        row.secret_config = {'token': 'ghp_original', 'passphrase': 'old'}
        row.save()
        row = self._put(row, {'passphrase': 'new'})
        self.assertNotIn(VALIDATED_AT, row.public_config)
        self.assertEqual(row.secret_config['token'], 'ghp_original')


class TheAddressSurvivesAnEditTests(_Base):
    """A by-address row's `{transport, url}` is not a stamp, and it still must not be wiped.

    The PUT replaces `public_config` wholesale except the reserved keys, and an edit screen
    posts the fields it knows about. `url` is not one of them today — so without a second
    reserved set, opening a by-address row and pressing Save would leave a connection to
    NOWHERE with its secret intact: no error, nothing on screen, and a run that can no
    longer reach a source it could reach a minute earlier.

    It is a SECOND set rather than an addition to `PUBLIC_CONFIG_KEYS`, because that set
    also answers "what may an adoption write", and adopting a secret out of another store
    says nothing about which host it belongs to.
    """

    def _put(self, row, public_config, secrets=None):
        request = Mock()
        request.user = self.project.owner
        update_connection(
            request,
            row.pk,
            ConnectionIn(
                project_id=self.project.id,
                integration=row.integration,
                name=row.name,
                public_config=public_config,
                secrets=secrets or {},
            ),
        )
        row.refresh_from_db()
        return row

    def _by_address_row(self):
        row = Connection.objects.create(
            owner=self.project.owner,
            project=self.project,
            integration='http',
            name='acme logs',
            public_config={'transport': 'sse', 'url': 'https://logs.acme.com/sse'},
        )
        row.secret_config = {'headers': '{"Authorization": "Bearer sk-live"}'}
        row.save(update_fields=['secret_config_enc'])
        return row

    def test_a_save_that_does_not_mention_the_address_keeps_it(self):
        row = self._put(self._by_address_row(), {})
        self.assertEqual(row.public_config['url'], 'https://logs.acme.com/sse')
        self.assertEqual(row.public_config['transport'], 'sse')

    def test_the_secret_survives_that_save_too(self):
        """Otherwise the row keeps its address and silently loses its credential, which is
        the same defect wearing the other hat."""
        row = self._put(self._by_address_row(), {})
        self.assertEqual(row.secret_config['headers'], '{"Authorization": "Bearer sk-live"}')

    def test_an_address_the_user_really_did_change_still_changes(self):
        """Preservation must not become immutability — moving a server is a real edit, and its
        secret is entered again for the new address."""
        moved = {'transport': 'http', 'url': 'https://logs2.acme.com/mcp'}
        with self.assertRaisesMessage(HttpError, 'enter them again'):
            self._put(self._by_address_row(), moved)
        new = {'headers': '{"Authorization": "Bearer new"}'}
        row = self._put(self._by_address_row(), moved, new)
        self.assertEqual(row.secret_config, new)
        self.assertEqual(row.public_config['url'], 'https://logs2.acme.com/mcp')
        self.assertEqual(row.public_config['transport'], 'http')

    def test_adoption_still_may_not_write_an_address(self):
        """The reason for two sets. `PUBLIC_CONFIG_KEYS` is the adoption write-allowlist;
        an address in it would be a key adoption may invent, and therefore get wrong."""
        from credentials_core import ADDRESS_KEYS, PUBLIC_CONFIG_KEYS

        self.assertFalse(ADDRESS_KEYS & PUBLIC_CONFIG_KEYS)


class AnEditMayNotCLEARAnIntegrationsOwnSettings(_Base):
    """THE SECURITY ONE. `approvers` is a Slack connection's named-approver list, and
    `_approver_allowlist` reads an EMPTY list as "anyone in the channel may approve" — so a
    key dropped by a form save does not fail closed, it silently widens who can greenlight a
    paid run. `channels` has the mirror-image cost in the other direction (an empty allowlist
    denies every channel, which is what made Slack mentions vanish), and `team_id` is
    what binds the workspace to the project at all.

    None of the three is in `PUBLIC_CONFIG_KEYS` and none should be: that set is the ADOPTION
    write-allowlist, and a backfill has no business inventing a channel list. They are kept
    the way an ADDRESS is kept — an omitted field means KEEP, a supplied one still wins — so
    preservation never turns into immutability.
    """

    def _slack_row(self):
        row = Connection.objects.create(
            owner=self.project.owner,
            workspace=self.project.workspace,
            integration='slack',
            name='Acme',
            public_config={
                'team_id': 'T9',
                'channels': ['C1', 'C2'],
                'approvers': 'U-BOSS',
                'team_name': 'Acme',
            },
        )
        row.secret_config = {'bot_token': 'xoxb-1'}
        row.save(update_fields=['secret_config_enc'])
        return row

    def _put(self, row, public_config):
        request = Mock(user=self.project.owner)
        update_connection(
            request,
            row.pk,
            ConnectionIn(
                project_id=self.project.id,
                integration=row.integration,
                name=row.name,
                public_config=public_config,
                secrets={},
            ),
        )
        row.refresh_from_db()
        return row

    def test_a_save_that_omits_the_approver_list_keeps_it(self):
        row = self._put(self._slack_row(), {'team_id': 'T9', 'channels': 'C1, C2'})
        self.assertEqual(row.public_config['approvers'], 'U-BOSS')

    def test_a_save_that_omits_the_team_id_keeps_it(self):
        row = self._put(self._slack_row(), {'channels': 'C1'})
        self.assertEqual(row.public_config['team_id'], 'T9')

    def test_a_setting_the_user_really_did_change_still_changes(self):
        row = self._put(self._slack_row(), {'channels': 'C3', 'approvers': 'U-OTHER'})
        self.assertEqual(row.public_config['channels'], 'C3')
        self.assertEqual(row.public_config['approvers'], 'U-OTHER')

    def test_only_the_integration_that_declared_them_keeps_them(self):
        from credentials_core import ADDRESS_KEYS, kept_keys

        self.assertEqual(kept_keys('github'), ADDRESS_KEYS)
        self.assertIn('approvers', kept_keys('slack'))

    def test_a_write_only_diagnostic_is_NOT_kept(self):
        """`team_name` has no reader anywhere in the repo. A reserved key that protects a
        value nobody reads is noise, and noise is what makes the real ones easy to drop."""
        row = self._put(self._slack_row(), {'team_id': 'T9'})
        self.assertNotIn('team_name', row.public_config)
