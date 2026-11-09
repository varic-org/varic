"""Slack 'Add to Slack' OAuth (logged-in-first): start signs the project into a
CSRF state; callback verifies it, exchanges the code, and stores the bot token on
the project's encrypted Connection — preserving any existing channel allowlist.
Hermetic: the oauth.v2.access exchange is patched."""

from unittest.mock import patch

from django.core import signing
from django.test import Client, TestCase, override_settings

from credentials_core import (
    TOKEN_SCOPES,
    VALID,
    VALIDATED_AT,
    VALIDATION_ERROR,
    record_state,
)

from ..fixtures import project_for
from ..models import Connection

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


class OAuthStartTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.other = get_user_model().objects.create_user(username='x', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    @override_settings(**_CFG)
    def test_start_returns_authorize_url_with_state(self):
        resp = self.client.get(f'{BASE}/slack/oauth/start/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 200)
        url = resp.json()['url']
        self.assertIn('slack.com/oauth/v2/authorize', url)
        self.assertIn('client_id=cid', url)
        self.assertIn('state=', url)

    @override_settings(SLACK_CLIENT_ID='', SLACK_CLIENT_SECRET='')
    def test_unconfigured_is_503(self):
        resp = self.client.get(f'{BASE}/slack/oauth/start/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 503)

    @override_settings(**_CFG)
    def test_cannot_start_for_someone_elses_project(self):
        self.client.force_login(self.other)
        resp = self.client.get(f'{BASE}/slack/oauth/start/?project_id={self.project.id}')
        self.assertEqual(resp.status_code, 404)


class OAuthCallbackTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.mallory = User.objects.create_user(username='mallory', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        # the session cookie rides Slack's Lax redirect → the callback is bound to
        # the logged-in initiator, not just the signed state.
        self.client.force_login(self.user)

    def _state(self, project_id=None):
        return signing.dumps({'project_id': project_id or self.project.id}, salt='slack-oauth')

    @override_settings(**_CFG)
    def test_callback_stores_token_and_team(self):
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('slack=connected', resp['Location'])
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        self.assertEqual(conn.secret_config['bot_token'], 'xoxb-new')
        self.assertEqual(conn.public_config['team_id'], 'T9')
        self.assertEqual(conn.public_config['installed_by'], self.user.id)
        self.assertEqual(conn.owner, self.user)

    @override_settings(**_CFG)
    def test_callback_preserves_existing_channels(self):
        c = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'channels': 'C1'},
        )
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        c.refresh_from_db()
        self.assertEqual(c.public_config['channels'], 'C1')  # allowlist survives
        self.assertEqual(c.public_config['team_id'], 'T9')  # team added

    @override_settings(**_CFG)
    def test_state_fixation_by_different_user_rejected(self):
        # Mallory replays Bob's valid state but completes it in HER session → rejected.
        # Mallory is in her OWN workspace (project_for gives each user a personal one), so
        # widening the guard from owner to workspace-access leaves this closed.
        self.client.force_login(self.mallory)
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=error', resp['Location'])
        self.assertIn('reason=not_a_member', resp['Location'])
        self.assertFalse(
            Connection.objects.filter(
                workspace=self.project.workspace, project__isnull=True, integration='slack'
            ).exists()
        )

    @override_settings(**_CFG)
    def test_a_workspace_member_who_is_not_the_owner_can_finish_the_install(self):
        """Start and callback must agree on who may connect. `start` authorizes through
        `Project.access_q` (workspace membership); the callback used to demand
        `project.owner`, so a colleague was sent to Slack, authorized there, and bounced
        with no way to tell why. Access is a WORKSPACE question in this codebase."""
        from devtools.models import WorkspaceMembership

        WorkspaceMembership.objects.create(
            workspace=self.project.workspace,
            user=self.mallory,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.ACTIVE,
        )
        self.client.force_login(self.mallory)
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=connected', resp['Location'])
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        # A workspace's connection (integrations connect once): made by whoever installed it.
        self.assertEqual(conn.owner_id, self.mallory.id)
        self.assertEqual(conn.public_config['installed_by'], self.mallory.id)

    @override_settings(**_CFG)
    def test_a_suspended_member_cannot_finish_the_install(self):
        """access_q requires an ACTIVE membership — an invited-but-not-accepted or
        suspended member is not authorized, exactly as they are not on `start`."""
        from devtools.models import WorkspaceMembership

        WorkspaceMembership.objects.create(
            workspace=self.project.workspace,
            user=self.mallory,
            role=WorkspaceMembership.Role.MEMBER,
            status=WorkspaceMembership.Status.SUSPENDED,
        )
        self.client.force_login(self.mallory)
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('reason=not_a_member', resp['Location'])
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    @override_settings(**_CFG)
    def test_anonymous_callback_rejected(self):
        self.client.logout()
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=error', resp['Location'])
        self.assertIn('reason=not_a_member', resp['Location'])
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    @override_settings(**_CFG)
    def test_team_already_bound_to_another_workspace_rejected(self):
        # team T9 is already connected to someone else's workspace
        other = project_for(self.mallory, name='other')
        Connection.objects.create(
            workspace=other.workspace,
            owner=self.mallory,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T9'},
        )
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=error', resp['Location'])
        self.assertFalse(
            Connection.objects.filter(
                workspace=self.project.workspace, project__isnull=True, integration='slack'
            ).exists()
        )

    @override_settings(**_CFG)
    def test_live_project_still_blocks_and_says_why(self):
        """The guard itself is unchanged for a LIVE project — and now names its reason,
        so the UI can say something a retry won't contradict."""
        other = project_for(self.mallory, name='other')
        Connection.objects.create(
            workspace=other.workspace,
            owner=self.mallory,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T9'},
        )
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=error', resp['Location'])
        self.assertIn('reason=team_bound_elsewhere', resp['Location'])

    @override_settings(**_CFG)
    def test_every_refusal_names_a_reason(self):
        """No refusal may go out bare: `?slack=error` with no reason is what made this
        class of failure undiagnosable from outside the database."""
        cases = {
            f'{BASE}/slack/oauth/callback/?error=access_denied': 'slack_denied',
            f'{BASE}/slack/oauth/callback/?code=c': 'missing_code_or_state',
            f'{BASE}/slack/oauth/callback/?code=c&state=forged': 'bad_state',
        }
        for url, reason in cases.items():
            with self.subTest(reason=reason):
                self.assertIn(f'reason={reason}', self.client.get(url)['Location'])

    @override_settings(**_CFG)
    def test_exchange_failure_names_a_reason(self):
        with patch('agentbuilder.slack.oauth_exchange', side_effect=Exception('bad_redirect_uri')):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('reason=exchange_failed', resp['Location'])

    @override_settings(**_CFG)
    def test_success_carries_no_reason(self):
        with patch('agentbuilder.slack.oauth_exchange', return_value=_TOKEN_RESP):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=connected', resp['Location'])
        self.assertNotIn('reason=', resp['Location'])

    @override_settings(**_CFG)
    def test_rotation_fields_persisted_when_present(self):
        resp = dict(_TOKEN_RESP, refresh_token='xoxe-1', expires_in=43200)
        with patch('agentbuilder.slack.oauth_exchange', return_value=resp):
            self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        self.assertEqual(conn.secret_config['refresh_token'], 'xoxe-1')
        self.assertGreater(conn.public_config['token_expires_at'], 0)

    @override_settings(**_CFG)
    def test_missing_access_token_rejected(self):
        with patch(
            'agentbuilder.slack.oauth_exchange', return_value={'ok': True, 'team': {'id': 'T9'}}
        ):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertIn('slack=error', resp['Location'])
        self.assertFalse(
            Connection.objects.filter(
                workspace=self.project.workspace, project__isnull=True, integration='slack'
            ).exists()
        )

    @override_settings(**_CFG)
    def test_exchange_network_error_redirects_not_500(self):
        import requests

        with patch(
            'agentbuilder.slack.oauth_exchange', side_effect=requests.ConnectionError('boom')
        ):
            resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('slack=error', resp['Location'])

    @override_settings(**_CFG)
    def test_bad_state_redirects_error_no_connection(self):
        resp = self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state=forged')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('slack=error', resp['Location'])
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    @override_settings(**_CFG)
    def test_slack_error_param_redirects_error(self):
        resp = self.client.get(f'{BASE}/slack/oauth/callback/?error=access_denied')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('slack=error', resp['Location'])


class ResolveAmbiguityTests(TestCase):
    def test_ambiguous_team_id_refuses(self):
        from django.contrib.auth import get_user_model

        from ..tasks import _resolve_slack_connection

        for name in ('a', 'b'):  # two workspaces' rows both claim team T9
            u = get_user_model().objects.create_user(username=f'u{name}', password='pw')
            p = project_for(u, name=name)
            Connection.objects.create(
                workspace=p.workspace,
                owner=u,
                integration='slack',
                name=name,
                public_config={'team_id': 'T9'},
            )
        self.assertIsNone(_resolve_slack_connection('T9', 'C1'))

    def test_a_row_bound_to_a_project_neither_wins_nor_blocks_the_match(self):
        """No project rung (agentbuilder 0023): a row with `project` set never acts, so it
        neither makes the workspace's row for the team look ambiguous nor answers alone."""
        from django.contrib.auth import get_user_model

        from ..tasks import _resolve_slack_connection

        u = get_user_model().objects.create_user(username='u2', password='pw')
        p = project_for(u, name='p')
        Connection.objects.create(project=p, owner=u, integration='slack', name='old',
                                  public_config={'team_id': 'T9'})  # fmt: skip
        self.assertIsNone(_resolve_slack_connection('T9', 'C1'))
        self.assertIsNone(_resolve_slack_connection(None, 'C1'))
        keep = Connection.objects.create(workspace=p.workspace, owner=u, integration='slack',
                                         name='new', public_config={'team_id': 'T9'})  # fmt: skip
        self.assertEqual(_resolve_slack_connection('T9', 'C1'), keep)


class TheVendorsAnswerIsRecorded(TestCase):
    """The exact twin of the desktop sign-in bug (c6f6a268), on the cloud plane.

    The callback completed a real OAuth exchange — stronger proof than any probe we could
    run afterwards — wrote the row, and stamped nothing. Since `slack` has no registry row,
    `POST /connections/{id}/validate/` refuses it, so the connection sat on `unchecked`
    permanently: a state the product could enter and never leave, on every installed Slack.

    What is pinned here is the asymmetry as much as the stamp. A SUCCESS is recorded; every
    refusal above the write returns before it, because a failed exchange says something about
    a CODE and not about a secret on this row, and `validated_at: None` written for it is a
    rejection Slack never made — which every reader treats as a real failure.
    """

    def setUp(self):
        from django.contrib.auth import get_user_model

        self.user = get_user_model().objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')
        self.client = Client()
        self.client.force_login(self.user)

    def _state(self):
        return signing.dumps({'project_id': self.project.id}, salt='slack-oauth')

    def _callback(self, exchange=None):
        with patch(
            'agentbuilder.slack.oauth_exchange', **(exchange or {'return_value': _TOKEN_RESP})
        ):
            return self.client.get(f'{BASE}/slack/oauth/callback/?code=c&state={self._state()}')

    def test_a_completed_install_leaves_the_row_reading_working(self):
        self._callback()
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        self.assertTrue(conn.public_config[VALIDATED_AT])
        self.assertEqual(conn.public_config[VALIDATION_ERROR], '')
        self.assertEqual(record_state(conn.public_config, can_check=False), VALID)

    def test_the_stamp_does_not_displace_the_install_facts_beside_it(self):
        self._callback()
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        self.assertEqual(conn.public_config['team_id'], 'T9')
        self.assertEqual(conn.public_config['installed_by'], self.user.id)

    def test_scopes_are_not_invented_for_a_vendor_that_reports_none(self):
        # `Verdict.scopes = None` means "this credential has no scope concept". A `[]` would
        # read back as "we asked and it has none", which is a different claim.
        self._callback()
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        self.assertNotIn(TOKEN_SCOPES, conn.public_config)

    def test_a_failed_exchange_stamps_nothing_at_all(self):
        # Not even a rejection: there is no row, and if there were one from an earlier
        # install its perfectly good token has not been refused by anybody.
        before = Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='slack',
            name='ws',
            public_config={'team_id': 'T9'},
        )
        resp = self._callback({'side_effect': RuntimeError('slack said no')})
        self.assertIn('reason=exchange_failed', resp['Location'])
        before.refresh_from_db()
        self.assertNotIn(VALIDATED_AT, before.public_config)
        self.assertNotIn(VALIDATION_ERROR, before.public_config)

    def test_an_ok_response_with_no_bot_token_stamps_nothing(self):
        resp = self._callback({'return_value': {'ok': True, 'team': {'id': 'T9'}}})
        self.assertIn('reason=no_bot_token', resp['Location'])
        self.assertFalse(
            Connection.objects.filter(
                workspace=self.project.workspace, project__isnull=True, integration='slack'
            ).exists()
        )

    def test_a_replaced_install_is_re_stamped_rather_than_keeping_the_old_verdict(self):
        # A second install mints a NEW bot token on the same row. Carrying the previous
        # stamp forward would be a verdict about bytes the row no longer holds.
        self._callback()
        conn = Connection.objects.get(
            workspace=self.project.workspace, project__isnull=True, integration='slack'
        )
        first = conn.public_config[VALIDATED_AT]
        conn.public_config = {**conn.public_config, VALIDATED_AT: '2020-01-01T00:00:00+00:00'}
        conn.save(update_fields=['public_config'])
        self._callback()
        conn.refresh_from_db()
        self.assertNotEqual(conn.public_config[VALIDATED_AT], '2020-01-01T00:00:00+00:00')
        self.assertTrue(conn.public_config[VALIDATED_AT] >= first[:4])
