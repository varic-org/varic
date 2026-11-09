"""Losing the Slack grant and getting it back: the ROUND TRIP, driven through both
real edges — the signed `tokens_revoked` webhook and the OAuth callback.

THE BUG THIS PINS (uat, 2026-09-13). Re-installing the Slack app to grant new scopes
fired `tokens_revoked`, which DELETED the workspace's connections. The reconnect then
minted a brand-new row with `channels: None`, and `_allowed_channels` denies by default
— so every `@varic` mention was matched to the project and dropped one step later, in
silence. Nothing in the product said the connection had died, and nothing said the
mention had been refused.

The revoke now MARKS (`grant_expired`, the same state a GitHub 401 records), so the row
— and every setting on it — survives to be revived in place.

Hermetic: `oauth.v2.access` is patched; the webhook is signed by hand.

    python3 -m pytest services/backend/agentbuilder/tests/test_slack_reconnect.py
"""

import json
from unittest.mock import patch

from django.core import signing
from django.test import Client, TestCase, override_settings

from credentials_core import EXPIRED, GRANT_EXPIRED, VALIDATED_AT, record_state

from ..fixtures import project_for
from ..models import Connection
from .test_slack_webhook import SECRET, _sign

BASE = '/api/agent/workflow'
_CFG = dict(
    SLACK_CLIENT_ID='cid',
    SLACK_CLIENT_SECRET='csec',
    SLACK_OAUTH_REDIRECT_URI='https://uat.varic.ai/cb/',
    SLACK_OAUTH_SUCCESS_URL='https://uat.varic.ai/',
)
_TOKEN_RESP = {
    'ok': True,
    'access_token': 'xoxb-new',
    'bot_user_id': 'B1',
    'team': {'id': 'T9', 'name': 'Acme'},
}


@override_settings(**_CFG)
class ReconnectTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    def _install(self, token='xoxb-new'):
        with patch(
            'agentbuilder.slack.oauth_exchange', return_value={**_TOKEN_RESP, 'access_token': token}
        ):
            state = signing.dumps({'project_id': self.project.id}, salt='slack-oauth')
            return self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={state}')

    def _revoke(self, team='T9'):
        body = json.dumps({'team_id': team, 'event': {'type': 'tokens_revoked'}}).encode()
        ts, sig = _sign(body)
        with patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': SECRET}):
            return self.client.post(
                f'{BASE}/webhook/slack/',
                data=body,
                content_type='application/json',
                HTTP_X_SLACK_REQUEST_TIMESTAMP=ts,
                HTTP_X_SLACK_SIGNATURE=sig,
            )

    def _row(self):
        return Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )

    def _set_channels(self, value):
        conn = self._row()
        conn.public_config = {**conn.public_config, 'channels': value}
        conn.save(update_fields=['public_config'])

    def test_a_revoked_grant_is_revived_in_place_with_its_settings(self):
        self._install(token='xoxb-old')
        self._set_channels(['C1'])
        first_id = self._row().id

        self._revoke()
        self.assertEqual(record_state(self._row().public_config, can_check=False), EXPIRED)

        self._install(token='xoxb-fresh')
        conn = self._row()
        self.assertEqual(conn.id, first_id)  # the SAME row, not a replacement
        self.assertEqual(Connection.objects.filter(integration='slack').count(), 1)
        self.assertEqual(conn.public_config['channels'], ['C1'])  # the allowlist survived
        self.assertFalse(conn.public_config[GRANT_EXPIRED])  # the expiry is cleared
        self.assertTrue(conn.public_config[VALIDATED_AT])  # and re-stamped fresh
        self.assertEqual(conn.secret_config['bot_token'], 'xoxb-fresh')

    def test_a_second_install_with_no_revoke_between_reuses_the_row_too(self):
        self._install(token='xoxb-1')
        self._set_channels('C1, C2')
        self._install(token='xoxb-2')
        conn = self._row()
        self.assertEqual(Connection.objects.filter(integration='slack').count(), 1)
        self.assertEqual(conn.public_config['channels'], 'C1, C2')
        self.assertEqual(conn.secret_config['bot_token'], 'xoxb-2')


@override_settings(**_CFG)
class TwoProjectsOnOneWorkspaceTests(TestCase):
    """THE DECISION, asserted in both directions.

    A Slack re-install mints ONE bot token for the workspace, and other projects hold
    their own rows carrying the old one. A reconnect revives ONLY the project that was
    signed into the consent; every other project's row stays expired until someone
    reconnects it deliberately (see `slack_oauth_callback` for why).

    The other half is the lockout this would otherwise create: marking instead of
    deleting leaves the expired row claiming the workspace, so the uniqueness guard and
    the mention resolver must both stop counting it — or the first reconnect after a
    revoke is refused outright, and the second is ruled ambiguous.
    """

    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.other_user = User.objects.create_user(username='other', password='pw')
        self.project = project_for(self.user, name='mine')
        self.other = project_for(self.other_user, name='theirs')
        self.client = Client()
        self.client.force_login(self.user)

    def _other_row(self, **public):
        conn = Connection.objects.create(
            workspace=self.other.workspace,
            owner=self.other_user,
            integration='slack',
            name='theirs',
            public_config={'team_id': 'T9', **public},
        )
        conn.secret_config = {'bot_token': 'xoxb-theirs'}
        conn.save()
        return conn

    def _install(self):
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            state = signing.dumps({'project_id': self.project.id}, salt='slack-oauth')
            return self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={state}')

    def _expire(self, conn):
        from django.utils import timezone

        from credentials_core import Verdict, stamps

        conn.public_config = {
            **conn.public_config,
            **stamps(Verdict(False, None, 'gone', expired=True), timezone.now().isoformat()),
        }
        conn.save(update_fields=['public_config'])
        return conn

    def test_an_expired_row_elsewhere_does_not_block_this_install(self):
        self._expire(self._other_row())
        self.assertIn('slack=connected', self._install()['Location'])

    def test_a_reconnect_here_never_revives_the_other_project(self):
        theirs = self._expire(self._other_row(channels=['C2']))
        self.assertIn('slack=connected', self._install()['Location'])  # ours did land
        theirs.refresh_from_db()
        self.assertEqual(record_state(theirs.public_config, can_check=False), EXPIRED)
        self.assertEqual(theirs.secret_config['bot_token'], 'xoxb-theirs')  # not our new one
        self.assertEqual(theirs.public_config['channels'], ['C2'])  # kept, waiting for them

    def test_a_live_row_elsewhere_still_blocks(self):
        self._other_row()  # unstamped == usable: a real binding, and the guard holds
        resp = self._install()
        self.assertIn('reason=team_bound_elsewhere', resp['Location'])

    def test_an_expired_row_never_makes_the_live_one_ambiguous(self):
        from ..tasks import _resolve_slack_connection

        self._expire(self._other_row())
        self._install()
        self.assertEqual(
            _resolve_slack_connection('T9', 'C1').workspace_id, self.project.workspace_id
        )


class TheResolverDoesNotGuessTests(TestCase):
    """Two rows that must never answer a mention, both found by reading this PR back.

    The sole-connection fallback was written for the single-workspace dogfood, and it ran
    even when the event NAMED a workspace we hold no row for — routing a stranger's
    mention into the one project that happens to exist. And a Slack row with no `team_id`
    is unreachable by the revoke webhook (which keys on the team), so it would go on
    routing on a token Slack has already killed, forever.
    """

    def setUp(self):
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def _row(self, **public):
        conn = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config=public,
        )
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()
        return conn

    def test_a_named_workspace_we_do_not_hold_is_not_guessed_at(self):
        from ..tasks import _resolve_slack_connection

        self._row(team_id='T1', channels=['C1'])
        self.assertIsNone(_resolve_slack_connection('T-STRANGER', 'C1'))

    def test_the_sole_connection_still_answers_when_no_team_was_supplied(self):
        from ..tasks import _resolve_slack_connection

        row = self._row(team_id='T1', channels=['C1'])
        self.assertEqual(_resolve_slack_connection(None, 'C1'), row)

    def test_a_row_with_a_token_and_no_team_can_never_route(self):
        """Nothing can ever mark it dead — `tokens_revoked` matches on `team_id`, and
        `token_expires_at` has no reader — so it would spend a revoked token forever."""
        from ..tasks import _resolve_slack_connection

        self._row(channels=['C1'])
        self.assertIsNone(_resolve_slack_connection(None, 'C1'))
        self.assertIsNone(_resolve_slack_connection('T9', 'C1'))
