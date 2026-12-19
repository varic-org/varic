"""GitHub for an agent follows the keys rule and never needs a project: a cloud agent acts with
its team's GitHub (the workspace's, on the Varic server); one on this computer with the person's
own, kept on this computer -- a team GitHub never reaches this computer (no GitHub proxy). Each
agent names the repos it works on itself; a project's repo is only the default.

Run (desktop profile): SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh
devtools.tests.test_agent_github_scope"""

import os
import threading
from unittest import mock

import django
import httpx

from credentials_core import Verdict

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import override_settings, tag

from credentials_core import GITHUB
from devtools import agents_github, execution
from devtools.credresolve.write import write_secret
from devtools.models import Agent
from devtools.tests.test_cloud_agents import AgentCase

ANSWER = mock.Mock(status_code=200, reason='OK', headers={}, json=lambda: [{'number': 7}])
VALID = mock.patch('devtools.github_probe.validate', return_value=Verdict(True, ('repo',), ''))


@tag('desktop')
class AgentGithubScope(AgentCase):
    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace

    def loose(self, repos=()):
        r = self.post(
            '/api/agents/', {'name': 'Loose', 'workspace_id': self.ws.id, 'repos': list(repos)}
        )
        self.assertEqual(r.status_code, 200, r.content)
        return Agent.objects.get(pk=r.json()['id'])

    def workspace_github(self, token):
        write_secret(None, GITHUB, token, workspace=self.ws, owner=self.user)

    def tool(self, agent, **args):
        turn = mock.Mock(agent=agent)
        with mock.patch('requests.request', return_value=ANSWER) as call:
            said = agents_github.tool(turn, 'github', {'path': '/pulls', **args})
        return said, call

    @override_settings(PERSONAL_LOGINS_STORE=False)
    def test_the_picker_says_which_repos_an_agent_gets_a_copy_of(self):
        self.workspace_github('ghp-team')
        type(self.project).objects.filter(pk=self.project.pk).update(github_repo='acme/Web')
        rows = [{'full_name': 'acme/web'}, {'full_name': 'acme/other'}]
        ctx = execution.of_agent(self.loose())
        for here, expected in ((False, [True, False]), (True, [True, True])):
            answer = mock.Mock(status_code=200, json=lambda: rows)
            with (
                mock.patch('requests.get', return_value=answer),
                mock.patch.object(agents_github, 'token', return_value='t'),
                mock.patch.object(agents_github.local_box, 'on_this_computer', return_value=here),
            ):
                got = agents_github.listed(ctx)['repos']
            self.assertEqual([r['clones'] for r in got], expected)

    @override_settings(PERSONAL_LOGINS_STORE=False)
    def test_a_cloud_agent_with_no_project_acts_with_its_teams_github_on_its_own_repo(self):
        self.workspace_github('ghp-team')
        agent = self.loose(['acme/web'])
        self.assertEqual(agents_github.token(execution.of_agent(agent)), 'ghp-team')
        said, call = self.tool(agent)
        self.assertIn('"number":7', said)
        self.assertEqual(
            call.call_args.args, ('GET', 'https://api.github.com/repos/acme/web/pulls')
        )
        self.assertEqual(call.call_args.kwargs['headers']['Authorization'], 'Bearer ghp-team')

    @override_settings(PERSONAL_LOGINS_STORE=True)
    def test_an_agent_on_this_computer_acts_with_my_github_saved_here(self):
        with VALID:
            r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/my-github/',
                                {'token': 'ghp-mine'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['connected'], True)
        agent = self.loose(['me/notes'])
        self.assertEqual(agents_github.token(execution.of_agent(agent)), 'ghp-mine')
        gone = self.client.delete(f'/api/devtools/workspaces/{self.ws.id}/my-github/')
        self.assertEqual(gone.json()['connected'], False)
        self.assertEqual(agents_github.token(execution.of_agent(agent)), '')

    @override_settings(PERSONAL_LOGINS_STORE=False)
    def test_hosted_refuses_a_just_me_github(self):
        r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/my-github/',
                            {'token': 'ghp-mine'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('kept on your own computer', r.json()['detail'])
        self.assertEqual(agents_github.token(execution.of_agent(self.loose())), '')

    def test_an_agent_calls_only_its_own_repos_and_a_projects_repo_is_the_default(self):
        self.workspace_github('ghp-team')
        on_project = Agent.objects.get(pk=self.agent['id'])
        _, call = self.tool(on_project)
        self.assertEqual(call.call_args.args[1], 'https://api.github.com/repos/o/r/pulls')
        on_project.repos = ['a/b', 'c/d']
        on_project.save()
        _, call = self.tool(on_project, repo='c/d')
        self.assertEqual(call.call_args.args[1], 'https://api.github.com/repos/c/d/pulls')
        for wrong in ({}, {'repo': 'o/r'}):
            with self.assertRaisesRegex(ValueError, 'a/b, c/d'):
                self.tool(on_project, **wrong)

    def test_repos_are_owner_slash_name(self):
        r = self.post(
            '/api/agents/', {'name': 'Bad', 'workspace_id': self.ws.id, 'repos': ['nope']}
        )
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('owner/name', r.json()['detail'])

    @mock.patch('devtools.agents_github.local_box.on_this_computer', lambda: True)
    def test_the_repo_picker_lists_what_the_agents_github_reaches(self):
        self.workspace_github('ghp-team')
        rows = [{'full_name': 'acme/web', 'private': True, 'id': 1}]
        listed = mock.Mock(status_code=200, json=lambda: rows, links={})
        with mock.patch('requests.get', return_value=listed) as get:
            r = self.client.get(f'/api/agents/github-repos/?workspace_id={self.ws.id}')
        self.assertEqual(r.status_code, 200, r.content)
        repo = {'full_name': 'acme/web', 'private': True, 'clones': True}
        self.assertEqual(r.json(), {'connected': True, 'repos': [repo]})
        self.assertEqual(get.call_args.kwargs['headers']['Authorization'], 'Bearer ghp-team')
        import requests

        with mock.patch('requests.get', side_effect=requests.ConnectionError('down')):
            down = self.client.get(f'/api/agents/github-repos/?workspace_id={self.ws.id}')
        self.assertEqual(down.status_code, 400, down.content)
        self.assertIn('Could not reach GitHub', down.json()['detail'])
        from agentbuilder.models import Connection

        Connection.objects.filter(workspace=self.ws, project=None).delete()
        with mock.patch('requests.get') as get:
            r = self.client.get(f'/api/agents/github-repos/?workspace_id={self.ws.id}')
        self.assertEqual(r.json(), {'connected': False, 'repos': []})
        get.assert_not_called()


@tag('desktop')
class TemplateGithubWithoutProject(AgentCase):
    """A GitHub template on an agent with no project: connect GitHub, then pick its repos --
    never a project."""

    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace
        self.ai = mock.patch.multiple('devtools.agents_login', available=lambda ctx: [{'id': 'openai'}],
                                      _server=lambda ctx, model='': {})  # fmt: skip

    def catalog(self):
        with self.ai:
            r = self.client.get(f'/api/agents/templates/?workspace_id={self.ws.id}')
        return {t['key']: t for t in r.json()}

    def make(self, **extra):
        body = {
            'key': 'release-notes',
            'workspace_id': self.ws.id,
            'inputs': {'time': '09:00'},
            **extra,
        }
        with self.ai:
            return self.post('/api/agents/from-template/', body)

    def test_with_no_github_it_is_missing_and_the_fix_never_names_a_project(self):
        self.assertEqual(self.catalog()['release-notes']['missing'], ['github'])
        r = self.make(repos=['acme/web'])
        self.assertEqual(r.status_code, 409, r.content)
        self.assertNotIn('project', r.json()['detail'])

    def test_with_github_the_agent_is_made_on_the_repos_picked(self):
        write_secret(None, GITHUB, 'ghp-team', workspace=self.ws, owner=self.user)
        self.assertEqual(self.catalog()['release-notes']['missing'], [])
        none = self.make()
        self.assertEqual(none.status_code, 400, none.content)
        self.assertIn('Choose the repo', none.json()['detail'])
        made = self.make(repos=['acme/web', 'acme/api'])
        self.assertEqual(made.status_code, 201, made.content)
        out = made.json()['agent']
        self.assertEqual((out['project_id'], out['repos']), (None, ['acme/web', 'acme/api']))


VALID_NOW = {'connected': True, 'state': 'valid', 'error': ''}


def _fine_grained(user_status=200, push=True):
    """GitHub for a fine-grained token: `/user` reports no scopes, `o/r` grants `push`."""

    def get(url, **kw):
        if url.endswith('/user'):
            return mock.Mock(status_code=user_status, headers={})
        return mock.Mock(status_code=200 if url.endswith('/o/r') else 404,
                         json=lambda: {'permissions': {'push': push}})  # fmt: skip

    return mock.patch('httpx.get', side_effect=get)


@tag('desktop')
@override_settings(PERSONAL_LOGINS_STORE=True)
class MyGithubFineGrained(AgentCase):
    """A fine-grained token reports no scopes: it is proven on the workspace's repos, and with
    no repo anywhere by GitHub knowing it -- only GitHub refusing it is a refusal."""

    def setUp(self):
        super().setUp()
        self.ws = self.project.workspace

    def save(self, user_status=200, push=True):
        with _fine_grained(user_status, push):
            return self.client.put(f'/api/devtools/workspaces/{self.ws.id}/my-github/',
                                   {'token': 'github_pat_x'}, content_type='application/json')  # fmt: skip

    def no_repo(self):
        self.project.github_repo = ''
        self.project.save(update_fields=['github_repo'])

    def read(self):
        return self.client.get(f'/api/devtools/workspaces/{self.ws.id}/my-github/').json()

    def test_with_no_repo_in_the_workspace_github_knowing_it_is_enough(self):
        self.no_repo()
        r = self.save()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), VALID_NOW)
        with mock.patch('httpx.get') as get:
            self.assertEqual(self.read(), VALID_NOW)
        get.assert_not_called()

    def test_with_no_repo_a_token_github_refuses_is_refused(self):
        self.no_repo()
        self.assertEqual(self.save(user_status=401).status_code, 400)

    def test_one_saved_while_github_was_down_is_asked_again_when_read(self):
        self.no_repo()
        down = {'connected': True, 'state': 'unchecked', 'error': ''}
        with mock.patch('httpx.get', side_effect=httpx.ConnectError('down')):
            r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/my-github/',
                                {'token': 'github_pat_x'}, content_type='application/json')  # fmt: skip
            self.assertEqual((r.json(), self.read()), (down, down))
        for answer in (403, 502):
            with _fine_grained(answer):
                said = self.read()
            self.assertEqual((said['connected'], said['state']), (True, 'unchecked'), answer)
            self.assertIn('GitHub answered, but would not check', said['error'])
        with _fine_grained():
            self.assertEqual(self.read(), VALID_NOW)

    def test_one_saved_while_github_was_down_that_cannot_push_is_refused_as_a_save_would(self):
        write_secret(None, GITHUB, 'github_pat_x', workspace=self.ws, owner=self.user)
        with _fine_grained(push=False):
            got = self.read()
        self.assertEqual((got['connected'], got['state']), (True, 'invalid'))
        self.assertIn('lacks push access', got['error'])

    def test_github_hanging_never_holds_the_answer_past_the_apps_own_limit(self):
        hung = threading.Event()
        self.addCleanup(hung.set)
        waits = mock.patch.multiple('devtools.workspace_keys', READ_S=0.05, SAVE_S=0.05)
        with waits, mock.patch('httpx.get', side_effect=lambda *a, **k: hung.wait(20)) as get:
            r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/my-github/',
                                {'token': 'github_pat_x'}, content_type='application/json')  # fmt: skip
            self.assertEqual(get.call_count, 1)  # saved, it is not asked about a second time
            down = {'connected': True, 'state': 'unchecked', 'error': ''}
            self.assertEqual((r.json(), self.read()), (down, down))

    def test_one_never_checked_without_the_repo_scope_is_refused_by_name(self):
        write_secret(None, GITHUB, 'ghp_x', workspace=self.ws, owner=self.user)
        answer = httpx.Response(200, headers={'X-OAuth-Scopes': 'gist, read:org'})
        with mock.patch('httpx.get', return_value=answer):
            got = self.read()
        self.assertEqual((got['connected'], got['state']), (True, 'invalid'))
        self.assertIn("missing the required 'repo' scope", got['error'])

    def test_one_never_checked_that_github_no_longer_knows_is_an_error(self):
        write_secret(None, GITHUB, 'github_pat_x', workspace=self.ws, owner=self.user)
        with _fine_grained(401):
            got = self.read()
        self.assertEqual((got['connected'], got['state']), (True, 'expired'))
        self.assertIn('no longer accepts', got['error'])

    def test_a_repo_it_can_push_to_proves_it(self):
        r = self.save()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), VALID_NOW)

    def test_a_repo_it_cannot_push_to_is_refused_and_nothing_saved(self):
        r = self.save(push=False)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('GitHub refused that token', r.json()['detail'])
        self.assertEqual(agents_github.token(execution.of_agent(self.loose())), '')

    def test_a_token_github_refuses_is_refused(self):
        r = self.save(user_status=401)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('GitHub refused that token', r.json()['detail'])
        self.assertEqual(agents_github.token(execution.of_agent(self.loose())), '')

    def loose(self):
        r = self.post('/api/agents/', {'name': 'Loose', 'workspace_id': self.ws.id, 'repos': []})
        return Agent.objects.get(pk=r.json()['id'])
