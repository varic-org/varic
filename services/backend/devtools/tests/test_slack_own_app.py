"""A workspace's own Slack app, managed in one place (Integrations), on either kind.

The socket hears what the webhook hears (`agentbuilder.slack_ingest`): button clicks too,
and on a server an @mention no agent takes goes on to the workflow; this computer's does
not. A save opens no socket in the web process. A paste is checked part by part, and
"connected" means the listener says it is listening.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_slack_own_app
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock, skipIf

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from agentbuilder.models import Connection
from devtools import agents_socket, slack_own_app
from devtools.factories import workspace_for

WHO = {'team_id': 'T1', 'team': 'Acme', 'user_id': 'UBOT', 'user': 'varic',
       'scopes': ','.join(slack_own_app.SCOPES)}  # fmt: skip
SDK = ('slack_sdk', 'slack_sdk.socket_mode', 'slack_sdk.socket_mode.response')


def envelope(kind, payload):
    return SimpleNamespace(type=kind, envelope_id='e1', payload=payload)


def mention(ts='5.0'):
    return {'team_id': 'T1', 'event_id': 'Ev1', 'event': {
        'type': 'app_mention', 'channel': 'C1', 'ts': ts, 'user': 'U1', 'text': '<@UBOT> hi'}}  # fmt: skip


class SocketHearsWhatTheWebhookHears(TestCase):
    def hear(self, req, workflow):
        client = mock.Mock()
        with (
            mock.patch.dict('sys.modules', {n: mock.Mock() for n in SDK}),
            mock.patch('devtools.agents_inbox.post') as post,
        ):
            agents_socket._on_request('T1', client, req, workflow=workflow)
        client.send_socket_mode_response.assert_called_once()  # acked
        return post

    def test_a_button_click_reaches_the_interaction_handler(self):
        click = {'type': 'block_actions', 'team': {'id': 'T1'}, 'user': {'id': 'U9', 'name': 'bo'},
                 'response_url': 'https://hooks/1',
                 'actions': [{'action_id': 'slack_gate_approve', 'value': '7'}]}  # fmt: skip
        with mock.patch('core.background.submit') as submit:
            self.hear(envelope('interactive', click), workflow=True)
        from agentbuilder.tasks import process_slack_interaction

        submit.assert_called_once_with(process_slack_interaction, 7, True, 'https://hooks/1',
                                       'bo', 'T1', 'U9')  # fmt: skip

    def test_on_a_server_a_mention_no_agent_takes_goes_on_to_the_workflow(self):
        post = self.hear(envelope('events_api', mention()), workflow=True)
        payload = post.call_args.kwargs['payload']
        self.assertEqual((payload['kind'], payload['otherwise']), ('mention', 'workflow'))

    def test_on_this_computer_a_mention_stays_with_the_agents(self):
        post = self.hear(envelope('events_api', mention()), workflow=False)
        payload = post.call_args.kwargs['payload']
        self.assertEqual(payload['kind'], 'mention')
        self.assertNotIn('otherwise', payload)

    def test_the_app_uninstalled_marks_the_row_expired(self):
        user = User.objects.create_user('u', 'u@t.com', 'pw')
        row = Connection(owner=user, workspace=workspace_for(user), integration='slack',
                         name='Slack', public_config={'team_id': 'T1'})  # fmt: skip
        row.secret_config = {'bot_token': 'xoxb-1', 'app_token': 'xapp-1'}
        row.save()
        self.hear(envelope('events_api', {'event': {'type': 'app_uninstalled'}}), workflow=False)
        row.refresh_from_db()
        self.assertTrue(row.public_config['grant_expired'])


class Paste(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)

    def put(self, bot='xoxb-1', app='xapp-1', who=WHO, opened=None, name='', **extra):
        opened = opened or {'ok': True, 'url': 'wss://x'}
        with (
            mock.patch('agentbuilder.slack.SlackClient.display_name', return_value=name),
            mock.patch('agentbuilder.slack.SlackClient.auth_test', return_value=who),
            mock.patch('requests.post', return_value=mock.Mock(json=lambda: opened)),
            mock.patch('requests.get', side_effect=OSError('no channels in a test')),
        ):
            return self.client.put(f'/api/agents/slack/?workspace_id={self.ws.id}',
                                   data={'bot': bot, 'app': app, **extra},
                                   content_type='application/json')  # fmt: skip

    def test_a_save_on_the_server_opens_no_socket(self):
        with mock.patch.object(agents_socket, '_connect') as connect:
            r = self.put(approvers='U1, U2')
        self.assertEqual(r.status_code, 200, r.content)
        connect.assert_not_called()
        self.assertEqual(agents_socket.CLIENTS, {})
        body = r.json()
        self.assertEqual((body['connected'], body['listening'], body['via']), (True, False, 'own'))
        self.assertEqual((body['kind'], body['approvers']), (slack_own_app.kind(), ['U1', 'U2']))
        self.assertEqual(body['reason'], slack_own_app.NOT_YET)
        self.assertTrue(body['connecting'])  # opening, not a fault: the page stays calm

    def test_the_handle_is_the_bots_display_name_not_its_username(self):
        # `auth.test` says `variclocal`; people type the manifest's `varic-local`.
        body = self.put(who={**WHO, 'user': 'variclocal'}, name='varic-local').json()
        self.assertEqual(body['bot_user'], 'varic-local')

    def test_an_own_app_needs_both_tokens(self):
        r = self.put(app='')
        self.assertEqual((r.status_code, r.json()['code']), (400, 'app_token'))
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    def test_each_refusal_names_the_part_to_fix(self):
        from agentbuilder.slack import SlackError

        self.assertEqual(self.put(bot='xoxp-1').json()['code'], 'bot_token')
        with mock.patch('agentbuilder.slack.SlackClient.auth_test',
                        side_effect=SlackError('invalid_auth')):  # fmt: skip
            r = self.client.put(f'/api/agents/slack/?workspace_id={self.ws.id}',
                                data={'bot': 'xoxb-1', 'app': 'xapp-1'},
                                content_type='application/json')  # fmt: skip
        self.assertEqual((r.json()['code'], r.json()['slack']), ('bot_token', 'invalid_auth'))
        refused = self.put(opened={'ok': False, 'error': 'invalid_auth'}).json()
        self.assertEqual((refused['code'], refused['detail']),
                         ('app_token', slack_own_app.APP_REFUSED))  # fmt: skip
        short = self.put(who={**WHO, 'scopes': 'chat:write'}).json()
        self.assertEqual(short['code'], 'scopes')
        self.assertIn('reactions:write', short['missing'])
        self.assertNotIn('files:write', short['missing'])
        self.assertFalse(Connection.objects.filter(integration='slack').exists())
        # an install made before files:write still connects: its data is posted as text
        slack_own_app.check_scopes(','.join(set(slack_own_app.SCOPES) - {'files:write'}))
        self.assertIn('files:write', slack_own_app.manifest()['oauth_config']['scopes']['bot'])

    def test_approvers_save_on_their_own(self):
        self.put()
        r = self.client.put(f'/api/agents/slack/approvers/?workspace_id={self.ws.id}',
                            data={'approvers': 'U7 U8'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        row = Connection.objects.get(integration='slack')
        self.assertEqual(row.public_config['approvers'], ['U7', 'U8'])

    @skipIf(slack_own_app.kind() == slack_own_app.COMPUTER, 'Add to Slack is the Cloud kind')
    @override_settings(SLACK_CLIENT_ID='c', SLACK_CLIENT_SECRET='s',
                       SLACK_OAUTH_REDIRECT_URI='https://x/cb/', SLACK_OAUTH_SUCCESS_URL='https://x/')  # fmt: skip
    def test_add_to_slack_is_offered_up_front_when_the_server_has_it(self):
        r = self.client.get(f'/api/agents/slack/?workspace_id={self.ws.id}').json()
        self.assertEqual((r['connected'], r['oauth_available']), (False, True))

    def test_without_it_the_page_knows_before_any_click(self):
        r = self.client.get(f'/api/agents/slack/?workspace_id={self.ws.id}').json()
        self.assertFalse(r['oauth_available'])

    def test_the_manifest_has_buttons_and_the_lifecycle_events(self):
        m = self.client.get('/api/agents/slack/manifest/').json()
        self.assertTrue(m['settings']['interactivity']['is_enabled'])
        self.assertIn('app_uninstalled', m['settings']['event_subscriptions']['bot_events'])
        self.assertEqual(m['features']['bot_user']['display_name'],
                         slack_own_app.HANDLE[slack_own_app.kind()])  # fmt: skip
        local = slack_own_app.manifest(slack_own_app.COMPUTER)
        self.assertEqual(local['features']['bot_user']['display_name'], 'varic-local')


class Listening(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        self.row = Connection(owner=self.user, workspace=workspace_for(self.user),
                              integration='slack', name='Slack', public_config={'team_id': 'T1'})  # fmt: skip
        self.row.secret_config = {'bot_token': 'xoxb-1', 'app_token': 'xapp-1'}
        self.row.save()
        self.addCleanup(agents_socket.CLIENTS.clear)

    def test_the_listener_connects_rows_and_drops_gone_ones(self):
        client = mock.Mock(is_connected=lambda: True)
        live = {'tokens': ('xoxb-1', 'xapp-1'), 'client': client, 'error': ''}
        with mock.patch.object(agents_socket, '_connect', return_value=live) as connect:
            call_command('slack_socket', '--once')
            self.assertEqual(list(agents_socket.CLIENTS), [self.row.pk])
            self.row.refresh_from_db()
            self.assertEqual(slack_own_app.listening(self.row), (True, ''))
            self.row.delete()
            agents_socket.ensure_all()
        connect.assert_called_once()
        client.close.assert_called_once()
        self.assertEqual(agents_socket.CLIENTS, {})

    def test_a_connect_that_failed_says_why_and_is_tried_again(self):
        failed = {'tokens': ('xoxb-1', 'xapp-1'), 'client': None,
                  'error': 'Slack didn’t accept the app-level token.'}  # fmt: skip
        with mock.patch.object(agents_socket, '_connect', return_value=failed) as connect:
            agents_socket.ensure_all()
            agents_socket.beat()
            agents_socket.ensure_all()
        self.assertEqual(connect.call_count, 2)
        self.row.refresh_from_db()
        self.assertEqual(slack_own_app.listening(self.row), (False, failed['error']))

    def test_a_client_that_lost_slack_is_replaced(self):
        up = {'value': True}
        dropped = mock.Mock(is_connected=lambda: up['value'])
        fresh = mock.Mock(is_connected=lambda: True)
        entries = [
            {'tokens': ('xoxb-1', 'xapp-1'), 'client': c, 'error': ''} for c in (dropped, fresh)
        ]
        with mock.patch.object(agents_socket, '_connect', side_effect=entries) as connect:
            agents_socket.ensure_all()
            up['value'] = False
            agents_socket.ensure_all()
            agents_socket.beat()
            self.assertEqual(connect.call_count, 1)
            self.row.refresh_from_db()
            self.assertFalse(slack_own_app.listening(self.row)[0])
            agents_socket.ensure_all()
            agents_socket.beat()
        self.assertEqual(connect.call_count, 2)
        self.assertIs(agents_socket.CLIENTS[self.row.pk]['client'], fresh)
        self.row.refresh_from_db()
        self.assertEqual(slack_own_app.listening(self.row), (True, ''))

    def test_a_beat_gone_quiet_is_not_listening(self):
        self.row.listened_at = timezone.now() - timedelta(minutes=5)
        self.assertEqual(slack_own_app.listening(self.row), (False, slack_own_app.STOPPED))

    def test_a_row_no_listener_ever_picked_up_stops_saying_connecting(self):
        self.assertEqual(slack_own_app.listening(self.row), (False, slack_own_app.NOT_YET))
        later = timezone.now() + timedelta(minutes=5)
        self.assertEqual(slack_own_app.listening(self.row, now=later),
                         (False, slack_own_app.STOPPED))  # fmt: skip

    def test_a_bot_token_alone_is_not_listening_on_this_computer(self):
        self.row.secret_config = {'bot_token': 'xoxb-1'}
        with mock.patch.object(slack_own_app, 'kind', return_value=slack_own_app.COMPUTER):
            self.assertEqual(slack_own_app.listening(self.row), (False, slack_own_app.BOT_ONLY))

    def test_on_a_server_a_bot_token_alone_is_heard_by_the_webhook(self):
        # A pasted bot token (a server without OAuth) or an Add to Slack row whose
        # `installed_by` an older form save dropped: the signed webhook hears both.
        self.row.secret_config = {'bot_token': 'xoxb-1'}
        with (
            mock.patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': 's'}),
            mock.patch.object(slack_own_app, 'kind', return_value=slack_own_app.CLOUD),
        ):
            self.assertEqual(slack_own_app.listening(self.row), (True, ''))

    def test_add_to_slack_listens_through_the_signed_webhook(self):
        self.row.secret_config = {'bot_token': 'xoxb-1'}
        self.row.public_config = {'team_id': 'T1', 'installed_by': self.user.pk}
        with mock.patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': 's'}):
            self.assertEqual(slack_own_app.listening(self.row), (True, ''))
        with mock.patch.dict('os.environ', {'VARIC_SLACK_SIGNING_SECRET': ''}):
            self.assertEqual(slack_own_app.listening(self.row),
                             (False, slack_own_app.NO_SECRET))  # fmt: skip


class ReviewRound(TestCase):
    """What the review found: a listener that dies with the database, a deploy that cannot see
    it, one Slack app on two listeners, events that cross teams or apps."""

    put = Paste.put

    def setUp(self):
        self.user = User.objects.create_user('rr', 'rr@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)
        self.addCleanup(agents_socket.CLIENTS.clear)

    def row(self, team='T1', app_token='xapp-1', **pub):
        # One Slack row per workspace: each row here is its own workspace's.
        n = Connection.objects.count()
        owner = User.objects.create_user(f'w{n}', f'w{n}@t.com', 'pw')
        conn = Connection(owner=owner, workspace=workspace_for(owner), integration='slack', name='Slack',
                          public_config={'team_id': team, **pub})  # fmt: skip
        conn.secret_config = {
            'bot_token': 'xoxb-1',
            **({'app_token': app_token} if app_token else {}),
        }
        conn.save()
        return conn

    def one_pass(self, beat_file=None):
        agents_socket._stop.clear()
        with mock.patch.object(
            agents_socket._wake, 'wait', side_effect=lambda _: agents_socket._stop.set()
        ):
            agents_socket._loop(beat_file)
        agents_socket._stop.clear()

    def test_each_pass_and_each_envelope_drops_dead_database_connections(self):
        with (
            mock.patch.object(agents_socket, '_fresh_db') as fresh,
            mock.patch.object(agents_socket, 'ensure_all'),
            mock.patch.object(agents_socket, 'beat'),
        ):
            self.one_pass()
            self.assertEqual(fresh.call_count, 1)
            with mock.patch.dict('sys.modules', {n: mock.Mock() for n in SDK}):
                agents_socket._on_request('T1', mock.Mock(), envelope('hello', {}))
            self.assertEqual(fresh.call_count, 2)
        with (
            mock.patch('django.db.close_old_connections') as close,
            mock.patch('django.db.connection.in_atomic_block', False),
        ):
            agents_socket._fresh_db()
        close.assert_called_once()

    def test_the_process_beats_with_no_rows_and_the_healthcheck_reads_it(self):
        import os
        import tempfile

        path = os.path.join(tempfile.mkdtemp(), 'beat')
        self.assertFalse(agents_socket.healthy(path))
        self.one_pass(path)
        self.assertTrue(agents_socket.healthy(path))
        self.assertFalse(agents_socket.healthy(path, now=os.path.getmtime(path) + 600))

    def test_a_beat_is_two_updates_however_many_rows(self):
        rows = [self.row(team=f'T{i}') for i in range(4)]
        up, down = mock.Mock(is_connected=lambda: True), mock.Mock(is_connected=lambda: False)
        for i, r in enumerate(rows):
            agents_socket.CLIENTS[r.pk] = {
                'tokens': (),
                'client': up if i % 2 else down,
                'error': 'x',
            }
        with self.assertNumQueries(2):
            agents_socket.beat()

    def test_one_slack_app_is_one_listener(self):
        self.row(team='T9', app_token='xapp-9', app_id='A1')
        with mock.patch.object(slack_own_app, 'app_id_of', return_value='A1'):
            r = self.put()
        self.assertEqual((r.status_code, r.json()['code']), (400, 'app_taken'))
        with mock.patch.object(slack_own_app, 'app_id_of', return_value='A2'):
            r = self.put(cloud_app_id='A2')
        self.assertEqual(r.json()['detail'], slack_own_app.APP_TAKEN_CLOUD)
        with mock.patch.object(slack_own_app, 'app_id_of', return_value='A2'):
            r = self.put(cloud_app_id='A3')
        self.assertEqual((r.status_code, r.json()['app_id']), (200, 'A2'))

    def test_saving_tokens_turns_a_turned_off_row_back_on(self):
        conn = self.row()
        Connection.objects.filter(pk=conn.pk).update(workspace=self.ws)
        Connection.objects.filter(pk=conn.pk).update(enabled=False)
        with mock.patch.object(slack_own_app, 'app_id_of', return_value=''):
            self.assertEqual(self.put().status_code, 200)
        conn.refresh_from_db()
        self.assertTrue(conn.enabled)

    def test_this_computer_ignores_buttons_and_a_server_drops_a_resent_click(self):
        click = {'type': 'block_actions', 'team': {'id': 'T1'}, 'user': {'id': 'U9'},
                 'actions': [{'action_id': 'slack_gate_approve', 'value': '7'}]}  # fmt: skip
        with (
            mock.patch.dict('sys.modules', {n: mock.Mock() for n in SDK}),
            mock.patch('core.background.submit') as submit,
        ):
            client = mock.Mock()
            agents_socket._on_request('T1', client, envelope('interactive', click), workflow=False)
            again = SimpleNamespace(
                type='interactive', envelope_id='e2', payload=click, retry_attempt=1
            )
            agents_socket._on_request('T1', client, again, workflow=True)
        submit.assert_not_called()
        self.assertEqual(client.send_socket_mode_response.call_count, 2)  # both acked

    def test_an_envelope_for_another_team_is_dropped_not_relabelled(self):
        with (
            mock.patch.dict('sys.modules', {n: mock.Mock() for n in SDK}),
            mock.patch('devtools.agents_inbox.post') as post,
        ):
            agents_socket._on_request(
                'T1', mock.Mock(), envelope('events_api', {**mention(), 'team_id': 'T2'})
            )
        post.assert_not_called()

    def test_removing_one_app_never_expires_the_other_on_the_same_team(self):
        from agentbuilder.slack_ingest import ingest_event

        own = self.row(app_id='A-OWN')
        varic = self.row(app_token='', installed_by=self.user.pk)  # no app_id on record
        ingest_event(
            {'team_id': 'T1', 'api_app_id': 'A-VARIC', 'event': {'type': 'app_uninstalled'}}
        )
        own.refresh_from_db(), varic.refresh_from_db()
        self.assertNotIn('grant_expired', own.public_config)
        self.assertTrue(varic.public_config['grant_expired'])
        ingest_event({'team_id': 'T1', 'api_app_id': 'A-OWN', 'event': {'type': 'tokens_revoked'}},
                     workflow=False, socket=True)  # fmt: skip
        own.refresh_from_db()
        self.assertTrue(own.public_config['grant_expired'])

    def test_varics_app_reads_listening_from_the_last_event_it_sent(self):
        from agentbuilder.slack_ingest import ingest_event

        varic = self.row(app_token='', installed_by=self.user.pk)
        own = self.row(team='T1', app_id='A-OWN')
        with mock.patch('devtools.agents_inbox.post'):
            ingest_event(
                {'team_id': 'T1', 'event': {'type': 'message', 'channel': 'C1', 'ts': '1'}}
            )
        varic.refresh_from_db(), own.refresh_from_db()
        self.assertIsNotNone(varic.listened_at)
        self.assertIsNone(own.listened_at)  # its socket's beat says, not Varic's webhook
