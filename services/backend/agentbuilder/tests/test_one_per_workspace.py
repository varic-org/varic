"""A workspace holds EXACTLY ONE GitHub connection and ONE Slack team (R617).

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_one_per_workspace
    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_one_per_workspace
"""

from unittest import mock

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase, tag

from credentials_core import GITHUB, GITHUB_PAT, row_for
from devtools import agents_socket
from devtools.credresolve import write_secret
from devtools.factories import mkproject, workspace_for

from ..models import Connection

BASE = '/api/agent/workflow/connections/'
TOKEN = row_for(GITHUB, GITHUB_PAT).secret_key


class Case(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.project = mkproject(name='One', owner=self.user)
        self.client.force_login(self.user)

    def row(self, integration='github', owner=None, **kw):
        row = Connection(
            owner=owner or self.user, workspace=self.ws, integration=integration,
            name=integration, public_config=kw.pop('public_config', {}),
        )  # fmt: skip
        row.secret_config = kw.pop('secrets', {})
        row.save()
        return row

    def send(self, method, url, body):
        return getattr(self.client, method)(url, data=body, content_type='application/json')


@tag('desktop')
class TheConstraint(Case):
    def test_a_second_workspace_github_or_slack_row_is_refused_by_the_database(self):
        for integration in ('github', 'slack'):
            self.row(integration)
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.row(integration)

    def test_named_resources_are_not_limited(self):
        self.row('mcp')
        self.row('mcp')
        self.assertEqual(Connection.objects.filter(integration='mcp').count(), 2)


@tag('desktop')
class SavingTheOneRow(Case):
    def test_saving_github_where_one_exists_replaces_it_in_place_with_its_new_owner(self):
        before = User.objects.create_user('prev', 'prev@t.com', 'pw')
        held = self.row(owner=before, secrets={TOKEN: 'ghp_old'},
                        public_config={'validated_at': 'then'})  # fmt: skip
        r = self.send('post', BASE, {
            'workspace_id': self.ws.id, 'integration': 'github', 'name': 'GitHub',
            'secrets': {TOKEN: 'ghp_new'},
        })  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['id'], held.id)
        held.refresh_from_db()
        self.assertEqual(held.secret_config[TOKEN], 'ghp_new')
        self.assertEqual(held.owner_id, self.user.id)  # commits are authored as `row.owner`
        self.assertNotIn('validated_at', held.public_config)

    def test_editing_the_token_takes_the_new_owner_too(self):
        before = User.objects.create_user('prev', 'prev@t.com', 'pw')
        held = self.row(owner=before, secrets={TOKEN: 'ghp_old'})
        body = {'integration': 'github', 'name': 'GitHub', 'secrets': {TOKEN: 'ghp_new'}}
        self.assertEqual(self.send('put', f'{BASE}{held.id}/', body).status_code, 200)
        held.refresh_from_db()
        self.assertEqual(held.owner_id, self.user.id)

    def test_the_project_writer_never_writes_github(self):
        with self.assertRaises(ValueError):
            write_secret(self.project, GITHUB, 'ghp_x')
        self.assertFalse(Connection.objects.filter(integration='github').exists())

    def test_a_workspace_write_replacing_the_token_resets_owner_and_stamps(self):
        before = User.objects.create_user('prev', 'prev@t.com', 'pw')
        held = self.row(owner=before, secrets={TOKEN: 'ghp_old'},
                        public_config={'validated_at': 'then'})  # fmt: skip
        write_secret(None, GITHUB, 'ghp_new', workspace=self.ws, owner=self.user)
        held.refresh_from_db()
        self.assertEqual((held.owner_id, held.public_config), (self.user.id, {}))


@tag('desktop')
class NobodyNamesASlackTeam(Case):
    def test_a_client_cannot_create_a_row_bound_to_a_team(self):
        r = self.send('post', BASE, {
            'workspace_id': self.ws.id, 'integration': 'slack', 'name': 'Slack',
            'public_config': {'team_id': 'TVICTIM'},
        })  # fmt: skip
        self.assertEqual(r.status_code, 422)
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    def test_a_client_cannot_rebind_the_workspaces_team(self):
        held = self.row('slack', public_config={'team_id': 'T1', 'channels': ['C1']})
        body = {'integration': 'slack', 'name': 'Slack', 'public_config': {'team_id': 'TVICTIM'}}
        self.assertEqual(self.send('put', f'{BASE}{held.id}/', body).status_code, 422)
        body['public_config'] = {'team_id': 'T1', 'channels': ['C2']}
        self.assertEqual(self.send('put', f'{BASE}{held.id}/', body).status_code, 200)
        held.refresh_from_db()
        self.assertEqual(held.public_config['team_id'], 'T1')


def _slack_says(team='T7', ok=True):
    """Slack's `auth.test` for the pasted bot token."""
    said = {'ok': True, 'team_id': team, 'team': 'Acme', 'user_id': 'UBOT'}
    reply = mock.Mock(json=lambda: said if ok else {'ok': False, 'error': 'invalid_auth'})
    return mock.patch('agentbuilder.slack.requests.post', return_value=reply)


@tag('desktop')
class PasteBindsTheTeamSlackNames(Case):
    """The Integrations form sends only the bot token: the team is the one Slack names for it."""

    def create(self, bot='xoxb-1', team='T7', ok=True):
        body = {'workspace_id': self.ws.id, 'integration': 'slack', 'name': 'Slack',
                'public_config': {'channels': '*'}, 'secrets': {'bot_token': bot}}  # fmt: skip
        with _slack_says(team, ok) as asked:
            return self.send('post', BASE, body), asked

    def test_the_team_is_stamped_from_the_token(self):
        r, asked = self.create()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(asked.call_args.kwargs['headers']['Authorization'], 'Bearer xoxb-1')
        row = Connection.objects.get(integration='slack')
        self.assertEqual(
            {k: row.public_config[k] for k in ('team_id', 'team_name', 'bot_user_id')},
            {'team_id': 'T7', 'team_name': 'Acme', 'bot_user_id': 'UBOT'},
        )

    def test_a_token_slack_refuses_saves_nothing(self):
        r, _ = self.create(ok=False)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('invalid_auth', r.json()['detail'])
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    def test_a_team_bound_to_another_workspace_is_refused(self):
        stranger = User.objects.create_user('x', 'x@t.com', 'pw')
        theirs = Connection(owner=stranger, workspace=workspace_for(stranger), integration='slack',
                            name='Slack', public_config={'team_id': 'T7'})  # fmt: skip
        theirs.secret_config = {'bot_token': 'xoxb-theirs'}
        theirs.save()
        r, _ = self.create()
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()['detail'], agents_socket.BOUND_ELSEWHERE)
        self.assertFalse(Connection.objects.filter(workspace=self.ws).exists())

    def test_a_new_token_for_another_team_on_the_workspaces_row_is_refused(self):
        held = self.row('slack', public_config={'team_id': 'T1'}, secrets={'bot_token': 'xoxb-0'})
        r, _ = self.create(team='T2')
        self.assertEqual(r.status_code, 400, r.content)
        held.refresh_from_db()
        self.assertEqual(held.secret_config['bot_token'], 'xoxb-0')

    def test_slack_unreachable_is_a_502_and_saves_nothing(self):
        import requests

        body = {'workspace_id': self.ws.id, 'integration': 'slack', 'name': 'Slack',
                'public_config': {'channels': '*'}, 'secrets': {'bot_token': 'xoxb-1'}}  # fmt: skip
        not_json = mock.Mock(json=mock.Mock(side_effect=ValueError('html')))
        for reply in ({'side_effect': requests.ConnectionError()}, {'return_value': not_json}):
            with self.subTest(reply=reply), mock.patch('agentbuilder.slack.requests.post', **reply):
                r = self.send('post', BASE, body)
            self.assertEqual(r.status_code, 502, r.content)
            self.assertEqual(
                r.json()['detail'], 'Could not reach Slack to check the bot token. Try again.'
            )
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    def test_an_unchanged_token_asks_slack_nothing(self):
        held = self.row('slack', public_config={'team_id': 'T1'}, secrets={'bot_token': 'xoxb-0'})
        body = {'integration': 'slack', 'name': 'Renamed', 'public_config': {'channels': ['C2']},
                'secrets': {'bot_token': ''}}  # fmt: skip
        with _slack_says() as asked:
            r = self.send('put', f'{BASE}{held.id}/', body)
        self.assertEqual(r.status_code, 200, r.content)
        asked.assert_not_called()
        held.refresh_from_db()
        self.assertEqual(held.public_config['team_id'], 'T1')


@tag('desktop')
class ActsHonoursTheProjectsAiSource(Case):
    def test_a_project_on_its_workspaces_ai_lists_the_workspace_key_as_acting(self):
        own = Connection.objects.create(
            owner=self.user, project=self.project, workspace=self.ws,
            integration='anthropic', name='Mine',
        )  # fmt: skip
        team = self.row('anthropic')
        self.project.ai_source = 'workspace'
        self.project.save(update_fields=['ai_source'])
        r = self.client.get(BASE, {'project_id': self.project.id, 'integration': 'anthropic'})
        acts = {row['id']: row['acts'] for row in r.json()}
        self.assertEqual(acts, {own.id: False, team.id: True})


def _http(user_status, granted=('o/r0',)):
    calls = []

    def get(url, **kw):
        calls.append(url)
        if url.endswith('/user'):
            return mock.Mock(status_code=user_status, headers={})
        ok = any(url.endswith(f'/repos/{r}') for r in granted)
        return mock.Mock(status_code=200 if ok else 404,
                         json=lambda: {'permissions': {'push': True}})  # fmt: skip

    return get, calls


@tag('desktop')
class TheGitHubCheck(Case):
    def check(self, user_status=200, granted=('o/r0',)):
        row = self.row(secrets={TOKEN: 'github_pat_x'})
        get, calls = _http(user_status, granted)
        with mock.patch('httpx.get', side_effect=get):
            r = self.send('post', f'{BASE}{row.id}/validate/', {})
        self.assertEqual(r.status_code, 200, r.content)
        row.refresh_from_db()
        return r.json(), row.public_config, calls

    def test_a_revoked_token_is_rejected_not_unreached_with_no_repo_anywhere(self):
        body, config, _ = self.check(user_status=401)
        self.assertFalse(body['unreached'])
        self.assertTrue(config.get('validation_error'), config)

    def test_the_repos_asked_are_distinct_and_capped(self):
        for i in range(8):
            mkproject(name=f'p{i}', owner=self.user, github_repo=f'o/r{i % 7}')
        body, config, calls = self.check(granted=('o/r6',))
        asked = [c for c in calls if '/repos/' in c]
        self.assertEqual(len(asked), 5)
        self.assertEqual(len(set(asked)), 5)


@tag('desktop')
class DesktopSlackPaste(Case):
    def paste(self, team='T1', bot='xoxb-2', app='xapp-2'):
        who = {'team_id': team, 'team': 'Acme', 'user_id': 'UBOT'}
        with (
            mock.patch('agentbuilder.slack.SlackClient.auth_test') as auth_test,
            mock.patch.object(agents_socket, 'ensure_all'),
            mock.patch('devtools.agents_slack.status', return_value={}),
        ):
            auth_test.return_value = who
            return agents_socket.save(None, self.user, bot, app, workspace=self.ws)

    def test_the_same_team_updates_the_one_row_and_keeps_its_settings(self):
        held = self.row('slack', public_config={'team_id': 'T1', 'channels': ['C1'],
                                                'approvers': ['U1']},
                        secrets={'bot_token': 'xoxb-1', 'app_token': 'xapp-1'})  # fmt: skip
        self.paste()
        held.refresh_from_db()
        self.assertEqual(list(Connection.objects.filter(integration='slack')), [held])
        self.assertEqual((held.public_config['channels'], held.public_config['approvers']),
                         (['C1'], ['U1']))  # fmt: skip
        self.assertEqual(held.secret_config['bot_token'], 'xoxb-2')

    def test_another_team_is_refused_and_nothing_is_deleted(self):
        held = self.row('slack', public_config={'team_id': 'T1'}, secrets={'bot_token': 'xoxb-1'})
        with self.assertRaises(ValueError):
            self.paste(team='T2')
        held.refresh_from_db()
        self.assertEqual(held.secret_config['bot_token'], 'xoxb-1')
