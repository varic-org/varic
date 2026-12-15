"""Integrations connect once per workspace: a connection made anywhere lands on the workspace
(`project` NULL), every project in it and every project-less agent or chat uses it, any active
member manages it, and nothing outside the workspace sees it. There is no project rung: a
row with `project` set is never listed and never acts (agentbuilder 0023 moved them all).

Run:
    infra/scripts/backend_tests.sh agentbuilder.tests.test_workspace_connections
    infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_workspace_connections
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import signing
from django.test import TestCase, override_settings, tag
from ninja.errors import HttpError

from credentials_core import private_reach, urlguard
from devtools import chat_sources, connection_scope
from devtools.factories import mkproject, workspace_for
from devtools.models import WorkspaceMembership

from ..agent_sources import _rows
from ..models import Connection, WorkflowDefinition, WorkflowRun
from ..tasks_slack import _resolve_slack_connection, _run_slack_connection

BASE = '/api/agent/workflow/connections/'
MCP = {'url': 'https://mcp.example.com/sse'}


def _member(ws, name, role=WorkspaceMembership.Role.MEMBER):
    user = User.objects.create_user(name, f'{name}@t.com', 'pw')
    WorkspaceMembership.objects.create(
        workspace=ws, user=user, role=role, status=WorkspaceMembership.Status.ACTIVE
    )
    return user


class Case(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('own', 'own@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.one = mkproject(name='One', owner=self.user)
        self.two = mkproject(name='Two', owner=self.user)
        self.client.force_login(self.user)

    def post(self, url, body):
        return self.client.post(url, data=body, content_type='application/json')

    def put(self, url, body):
        return self.client.put(url, data=body, content_type='application/json')

    def create(self, **body):
        body = {'integration': 'mcp', 'name': 'Docs', 'public_config': MCP, **body}
        r = self.post(BASE, body)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def listed(self, **params):
        r = self.client.get(BASE, params)
        self.assertEqual(r.status_code, 200, r.content)
        return {row['id'] for row in r.json()}

    def row(self, project=None, workspace=None, integration='github', **kw):
        return Connection.objects.create(
            owner=self.user, project=project, workspace=workspace, integration=integration,
            name=kw.pop('name', integration), **kw,
        )  # fmt: skip


@tag('desktop')
class ConnectedOnceTests(Case):
    def test_made_from_a_project_it_is_the_workspaces_and_every_project_sees_it(self):
        made = self.create(project_id=self.one.id)
        row = Connection.objects.get(pk=made['id'])
        self.assertEqual((row.project_id, row.workspace_id), (None, self.ws.id))
        self.assertIn(made['id'], self.listed(project_id=self.two.id))
        self.assertIn(made['id'], self.listed(workspace_id=self.ws.id))
        self.assertIn(made['id'], self.listed())

    def test_a_project_less_chat_and_agent_use_it(self):
        made = self.create(workspace_id=self.ws.id)['id']
        self.assertEqual(chat_sources.selection(None, [made], self.ws), {str(made)})
        self.assertEqual([r['id'] for r in _rows(None, self.ws)], [made])
        self.assertEqual([r['id'] for r in _rows(self.two)], [made])

    def test_another_workspace_never_sees_or_changes_it(self):
        made = self.create()['id']
        stranger = User.objects.create_user('x', 'x@t.com', 'pw')
        theirs = mkproject(name='Theirs', owner=stranger)
        self.client.force_login(stranger)
        self.assertNotIn(made, self.listed())
        self.assertNotIn(made, self.listed(project_id=theirs.id))
        self.assertEqual(self.client.get(BASE, {'workspace_id': self.ws.id}).status_code, 403)
        body = {'integration': 'mcp', 'name': 'Mine now', 'public_config': MCP}
        self.assertEqual(self.put(f'{BASE}{made}/', body).status_code, 404)
        self.assertEqual(self.post(f'{BASE}{made}/enabled/', {'enabled': False}).status_code, 404)
        self.assertEqual(self.client.delete(f'{BASE}{made}/').status_code, 404)
        self.assertEqual(_rows(theirs), [])
        with self.assertRaises(HttpError):
            chat_sources.selection(theirs, [made])

    def test_any_member_manages_it(self):
        made = self.create()['id']
        self.client.force_login(_member(self.ws, 'mate'))
        body = {'integration': 'mcp', 'name': 'Renamed', 'public_config': MCP}
        self.assertEqual(self.put(f'{BASE}{made}/', body).json()['name'], 'Renamed')
        r = self.post(f'{BASE}{made}/enabled/', {'enabled': False})
        self.assertEqual(r.json()['enabled'], False)
        self.assertEqual(self.create(name='Theirs')['name'], 'Theirs')
        self.assertEqual(self.client.delete(f'{BASE}{made}/').status_code, 200)
        self.assertFalse(Connection.objects.filter(pk=made).exists())

    def test_the_workspaces_row_acts_for_every_project_and_a_project_row_never_does(self):
        shared = self.row(workspace=self.ws)
        self.row(project=self.one)
        for project in (self.one, self.two):
            self.assertEqual(connection_scope.first(project, 'github'), shared)
        self.assertEqual(connection_scope.first(None, 'github', self.ws), shared)


@tag('desktop')
class SlackOnceTests(Case):
    def slack(self, **kw):
        conn = self.row(
            workspace=self.ws, integration='slack', public_config={'team_id': 'T1', 'channels': '*'}
        )
        conn.secret_config = {'bot_token': 'xoxb-1'}
        conn.save()
        return conn

    def test_a_mention_and_a_run_find_the_workspaces_slack(self):
        conn = self.slack()
        self.assertEqual(_resolve_slack_connection('T1', 'C1'), conn)
        d = WorkflowDefinition.objects.create(owner=self.user, project=self.one, name='w')
        run = WorkflowRun.objects.create(definition=d, owner=self.user, project=self.one)
        self.assertEqual(_run_slack_connection(run), conn)

    @override_settings(
        SLACK_CLIENT_ID='cid', SLACK_CLIENT_SECRET='csec',
        SLACK_OAUTH_REDIRECT_URI='https://x/cb/', SLACK_OAUTH_SUCCESS_URL='https://x/',
    )  # fmt: skip
    def test_add_to_slack_from_the_workspace_connects_the_workspace(self):
        self.client.force_login(_member(self.ws, 'mate'))
        r = self.client.get('/api/agent/workflow/slack/oauth/start/', {'workspace_id': self.ws.id})
        self.assertEqual(r.status_code, 200, r.content)
        state = signing.dumps({'workspace_id': self.ws.id}, salt='slack-oauth')
        token = {'ok': True, 'access_token': 'xoxb-new', 'team': {'id': 'T9', 'name': 'Acme'}}
        with patch('agentbuilder.slack.oauth_exchange', return_value=token):
            r = self.client.get(f'/api/agent/workflow/slack/oauth/callback/?code=c&state={state}')
        self.assertIn('slack=connected', r['Location'])
        conn = Connection.objects.get(integration='slack')
        self.assertEqual((conn.project_id, conn.workspace_id), (None, self.ws.id))
        self.assertEqual(connection_scope.first(self.two, 'slack'), conn)

    def install(self, project):
        state = signing.dumps({'project_id': project.id}, salt='slack-oauth')
        token = {'ok': True, 'access_token': 'xoxb-new', 'team': {'id': 'T1', 'name': 'Acme'}}
        with patch('agentbuilder.slack.oauth_exchange', return_value=token):
            return self.client.get(
                f'/api/agent/workflow/slack/oauth/callback/?code=c&state={state}'
            )

    @override_settings(
        SLACK_CLIENT_ID='cid', SLACK_CLIENT_SECRET='csec',
        SLACK_OAUTH_REDIRECT_URI='https://x/cb/', SLACK_OAUTH_SUCCESS_URL='https://x/',
    )  # fmt: skip
    def test_the_same_team_here_is_a_reconnect_and_elsewhere_a_refusal(self):
        mine = self.slack()
        # A row bound to a project of this workspace (the shape 0023 removed) is no binding.
        self.row(project=self.one, workspace=self.ws, integration='slack',
                 public_config={'team_id': 'T1'})  # fmt: skip
        self.assertIn('slack=connected', self.install(self.two)['Location'])
        mine.refresh_from_db()
        self.assertEqual(mine.secret_config['bot_token'], 'xoxb-new')
        self.assertEqual(mine.public_config['channels'], '*')
        ours = Connection.objects.filter(integration='slack', project__isnull=True)
        self.assertEqual(list(ours), [mine])

        stranger = User.objects.create_user('x', 'x@t.com', 'pw')
        theirs = mkproject(name='Theirs', owner=stranger)
        self.client.force_login(stranger)
        r = self.install(theirs)
        self.assertIn('reason=team_bound_elsewhere', r['Location'])
        self.assertFalse(Connection.objects.filter(workspace=theirs.workspace).exists())

    @override_settings(
        SLACK_CLIENT_ID='cid', SLACK_CLIENT_SECRET='csec',
        SLACK_OAUTH_REDIRECT_URI='https://x/cb/', SLACK_OAUTH_SUCCESS_URL='https://x/',
    )  # fmt: skip
    def test_another_team_is_refused_and_the_workspaces_team_keeps_its_row(self):
        """One Slack team per workspace (R617): a second team's install is refused in a plain
        sentence, and the team already here keeps its token, channels and approvers."""
        theirs = self.row(workspace=self.ws, integration='slack',
                          public_config={'team_id': 'T0', 'channels': ['C0'], 'approvers': ['U0']})  # fmt: skip
        theirs.secret_config = {'bot_token': 'xoxb-0'}
        theirs.save()
        self.assertIn('reason=workspace_has_another_team', self.install(self.one)['Location'])
        theirs.refresh_from_db()
        self.assertEqual(theirs.public_config['channels'], ['C0'])
        self.assertEqual(theirs.public_config['approvers'], ['U0'])
        self.assertEqual(theirs.secret_config['bot_token'], 'xoxb-0')
        self.assertEqual(list(Connection.objects.filter(integration='slack')), [theirs])


@tag('desktop')
class ProjectRowTests(Case):
    def test_an_owner_no_longer_a_member_cannot_touch_the_projects_own_rows(self):
        key = self.row(project=self.one, workspace=self.ws, integration='anthropic')
        WorkspaceMembership.objects.filter(workspace=self.ws, user=self.user).update(
            status=WorkspaceMembership.Status.SUSPENDED
        )
        body = {'integration': 'anthropic', 'name': 'Mine', 'public_config': {}}
        self.assertEqual(self.put(f'{BASE}{key.id}/', body).status_code, 404)
        self.assertEqual(self.post(f'{BASE}{key.id}/enabled/', {'enabled': False}).status_code, 404)
        self.assertEqual(self.post(f'{BASE}{key.id}/validate/', {}).status_code, 404)
        self.assertEqual(self.client.delete(f'{BASE}{key.id}/').status_code, 404)
        self.assertTrue(Connection.objects.filter(pk=key.pk).exists())


def _github(url, **kw):
    from unittest.mock import Mock

    if url.endswith('/user'):  # a fine-grained token reports no scopes
        return Mock(status_code=200, headers={})
    return Mock(status_code=200 if url.endswith('/o/r') else 404,
                json=lambda: {'permissions': {'push': True}})  # fmt: skip


@tag('desktop')
class ValidateGitHubTests(Case):
    def validate(self):
        from credentials_core import GITHUB_PAT, row_for

        row = self.row(workspace=self.ws)
        row.secret_config = {row_for('github', GITHUB_PAT).secret_key: 'github_pat_x'}
        row.save()
        with patch('httpx.get', side_effect=_github):
            r = self.post(f'{BASE}{row.id}/validate/', {})
        self.assertEqual(r.status_code, 200, r.content)
        row.refresh_from_db()
        return r.json(), row.public_config

    def test_a_fine_grained_token_is_proven_on_a_workspace_projects_repo(self):
        self.two.github_repo = 'o/r'
        self.two.save(update_fields=['github_repo'])
        self.one.github_repo = 'o/gone'
        self.one.save(update_fields=['github_repo'])
        body, config = self.validate()
        self.assertFalse(body['unreached'])
        self.assertFalse(config.get('validation_error'), config)
        self.assertTrue(config.get('validated_at'), config)

    def test_with_no_repo_in_the_workspace_nothing_was_asked_and_nothing_is_refused(self):
        body, config = self.validate()
        self.assertTrue(body['unreached'])
        self.assertFalse(config.get('validation_error'), config)


@tag('desktop')
class CatalogTests(Case):
    def test_the_workspace_reads_the_catalog_and_a_stranger_does_not(self):
        url = f'/api/devtools/workspaces/{self.ws.id}/integrations/catalog/'
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(User.objects.create_user('x', 'x@t.com', 'pw'))
        self.assertEqual(self.client.get(url).status_code, 403)


@override_settings(BOX_RPC_TRANSPORT='redis')  # a hosted server
class DestinationTests(Case):
    def test_a_hosted_server_refuses_an_internal_address(self):
        for url in ('https://169.254.169.254/x', 'http://localhost:8080/mcp', 'https://10.0.0.5/'):
            with self.subTest(url):
                r = self.post(
                    BASE, {'integration': 'mcp', 'name': 'x', 'public_config': {'url': url}}
                )
                self.assertEqual(r.status_code, 422, r.content)
        row = self.create(secrets={'Authorization': 'Bearer one'})
        r = self.put(f'{BASE}{row["id"]}/', {'integration': 'mcp', 'name': 'Docs',
                                             'public_config': {'url': 'https://127.0.0.1/'},
                                             'secrets': {'Authorization': 'Bearer one'}})  # fmt: skip
        self.assertEqual(r.status_code, 422, r.content)

    def test_accepted_plain_http_to_an_allowed_host_carries_the_note(self):
        allowed = private_reach.load('10.20.0.0/16', discovered=())
        note = "Plain http: traffic to qa.corp.example isn't encrypted inside your network."

        def save(url, address='10.20.3.4'):
            infos = [(2, 1, 6, '', (address, 0))]
            with patch.object(private_reach, '_installed', allowed), \
                    patch.object(urlguard.socket, 'getaddrinfo', return_value=infos):  # fmt: skip
                return self.post(BASE, {'integration': 'http', 'name': url[:12],
                                        'public_config': {'url': url}})  # fmt: skip

        r = save('http://qa.corp.example:8080/mcp')
        self.assertEqual((r.status_code, r.json()['note']), (200, note))
        self.assertEqual(save('https://qa.corp.example/mcp').json()['note'], '')
        refused = save('http://qa.corp.example/mcp', address='10.99.0.1')
        self.assertEqual(refused.status_code, 422)
        self.assertNotIn('Plain http', refused.content.decode())

    def test_a_new_address_does_not_take_the_saved_secrets(self):
        row = self.create(secrets={'Authorization': 'Bearer one', 'X-Team': 'acme'})
        url, moved = f'{BASE}{row["id"]}/', {'url': 'https://attacker.example/mcp'}
        body = {'integration': 'mcp', 'name': 'Docs', 'public_config': moved}
        self.assertEqual(self.put(url, body).status_code, 422)
        stored = Connection.objects.get(pk=row['id'])
        self.assertEqual((stored.public_config['url'], stored.secret_config['X-Team']),
                         (MCP['url'], 'acme'))  # fmt: skip
        r = self.put(url, {**body, 'secrets': {'Authorization': 'Bearer two'}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Connection.objects.get(pk=row['id']).secret_config,
                         {'Authorization': 'Bearer two'})  # fmt: skip
        r = self.put(url, {**body, 'name': 'Renamed', 'secrets': {'Authorization': ''}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Connection.objects.get(pk=row['id']).secret_config,
                         {'Authorization': 'Bearer two'})  # fmt: skip
