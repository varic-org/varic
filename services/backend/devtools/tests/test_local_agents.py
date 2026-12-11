"""Agents on the desktop profile: a project on this computer runs its agent turns on "This
computer", in the person's own folder, and may pay with the Claude subscription it chose.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_agents
"""

from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from .. import agents_box, agents_login, execution, local_box
from ..factories import mkproject
from ..models import HostWork, Project, WorkerHost

APP_TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')
FOLDER = '/Users/me/code/mine'
TOKEN = 'sk-ant-oat-FAKE-not-a-real-token'


@tag('desktop')
@skipUnless(APP_TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
class LocalAgentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw', is_staff=True)
        self.client.force_login(self.user)
        self.project = mkproject(owner=self.user, name='Mine', execution_mode='local')
        self.here = local_box.attach(self.project, FOLDER)
        self.bearer = local_box.mint_local_token(self.here)
        WorkerHost.objects.filter(pk=self.here.pk).update(
            last_seen_at=timezone.now()
        )  # it checked in
        r = self.client.put(f'/api/devtools/projects/{self.project.id}/credentials/',
                            data={'claude_oauth_token': TOKEN}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        Project.objects.filter(pk=self.project.pk).update(model_access='subscription')
        self.project.refresh_from_db()

    def post(self, url, body):
        return self.client.post(url, data=body, content_type='application/json')

    def test_the_box_agent_here_takes_agent_turns(self):
        self.here.refresh_from_db()
        self.assertIn('agents', self.here.work_kinds)

    def test_a_turn_runs_here_in_the_folder_on_the_subscription(self):
        self.assertEqual(
            agents_login.available(execution.of_project(self.project))[0]['id'], 'anthropic'
        )
        agent = self.post('/api/agents/', {'name': 'Helper', 'project_id': self.project.id}).json()
        r = self.post(f'/api/agents/{agent["id"]}/turns/', {'prompt': 'hi'})
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.get('/api/devtools/host/next-work/?kinds=agents&protocol=2',
                            HTTP_AUTHORIZATION=f'Bearer {self.bearer}')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        spec = agents_box.spec(HostWork.objects.get(pk=r.json()['work_id']))
        self.assertEqual(spec['folder'], FOLDER)
        self.assertEqual(spec['login'], {'provider': 'anthropic', 'oauth': TOKEN})

    def test_each_provider_says_whose_login_it_is_never_workspace(self):
        from ..credresolve import TEAM
        from ..models import ProjectCredential, WorkspaceCredential

        def labels(ctx):
            return {p['id']: p['label'] for p in agents_login.available(ctx)}

        ws = self.project.workspace

        def keys(row, **found):
            row.extra_provider_keys = found
            row.save()

        keys(WorkspaceCredential.objects.get_or_create(workspace=ws)[0], openai='sk-mine')
        # Saved on this computer for the workspace: just me, as the subscription always is.
        self.assertEqual(labels(execution.of_workspace(ws))['openai'], 'OpenAI · Just me')
        project = labels(execution.of_project(self.project))
        self.assertEqual(project['anthropic'], 'Claude · this computer’s sign-in')
        self.assertEqual(project['openai'], 'OpenAI · Just me')
        keys(ProjectCredential.objects.get(project=self.project), openai='sk-project')
        self.assertEqual(
            labels(execution.of_project(Project.objects.get(pk=self.project.pk)))['openai'],
            'OpenAI · This project',
        )
        with (
            mock.patch.object(agents_login, 'resolved_keys', return_value={'google': ('p', TEAM)}),
            mock.patch.object(
                agents_login, 'team_workspace', return_value={'id': 7, 'name': 'Acme'}
            ),
        ):
            self.assertEqual(labels(execution.of_workspace(ws))['google'], 'Gemini · Acme team')

    def test_slack_pasted_in_a_project_connects_its_workspace(self):
        from agentbuilder.models import Connection

        from .. import agents_socket
        from ..factories import workspace_for

        def put(project, bot, app):
            return self.client.put(f'/api/agents/slack/?project_id={project.id}',
                                   data={'bot': bot, 'app': app}, content_type='application/json')  # fmt: skip

        who = {'team_id': 'T1', 'team': 'Acme', 'user_id': 'UBOT'}
        with (
            mock.patch('agentbuilder.slack.SlackClient.display_name', return_value=''),
            mock.patch('agentbuilder.slack.SlackClient.auth_test') as auth_test,
            mock.patch('devtools.slack_own_app.check_app_token'),
            mock.patch.object(agents_socket, 'ensure_all'),
        ):
            auth_test.return_value = who
            r = put(self.project, 'xoxb-1', 'xapp-1')
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(r.json()['team'], 'Acme')
            row = Connection.objects.get(integration='slack')
            self.assertEqual((row.project_id, row.workspace_id), (None, self.project.workspace_id))
            other = mkproject(owner=self.user, name='Other', execution_mode='local')
            local_box.attach(other, FOLDER + '-2')
            self.assertEqual(put(other, 'xoxb-2', 'xapp-2').status_code, 200)  # the same row
            self.assertEqual(
                list(Connection.objects.filter(integration='slack').values_list('workspace_id', 'project_id')),
                [(self.project.workspace_id, None)],
            )  # fmt: skip
            stranger = User.objects.create_user('x', 'x@example.com', 'pw')
            Connection.objects.filter(integration='slack').update(workspace=workspace_for(stranger))
            twice = put(self.project, 'xoxb-3', 'xapp-3')
            self.assertEqual(twice.status_code, 400)  # its events could not tell the two apart
            self.assertIn('already connected to another Varic workspace', twice.json()['detail'])
            Connection.objects.filter(integration='slack').update(workspace=self.project.workspace)
            r = put(self.project, '', '')
        self.assertFalse(r.json()['connected'])
        self.assertFalse(Connection.objects.filter(integration='slack').exists())

    def test_slack_tokens_slack_refuses_are_a_sentence(self):
        from agentbuilder.slack import SlackError

        refused = SlackError('invalid_auth')
        with (
            mock.patch('agentbuilder.slack.SlackClient.display_name', return_value=''),
            mock.patch('agentbuilder.slack.SlackClient.auth_test') as auth_test,
        ):
            auth_test.side_effect = refused
            r = self.client.put(f'/api/agents/slack/?project_id={self.project.id}',
                                data={'bot': 'xoxb-1', 'app': 'xapp-1'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('invalid_auth', r.json()['detail'])


@tag('desktop')
@skipUnless(APP_TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
class DeleteKeepsWorkTests(TestCase):
    def test_deleting_an_agent_names_the_worktree_it_left_with_work(self):
        import subprocess
        import tempfile
        from pathlib import Path

        from agents_core import worktrees

        user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(user)
        repo = Path(tempfile.mkdtemp())
        for args in (['init', '-q', '-b', 'main'], ['commit', '-q', '--allow-empty', '-m', 'init']):
            subprocess.run(
                ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=repo, check=True
            )
        project = mkproject(owner=user, name='Mine', execution_mode='local')
        local_box.attach(project, str(repo))
        agent = self.client.post('/api/agents/', data={'name': 'A', 'project_id': project.id, 'sandbox': False},
                                 content_type='application/json').json()  # fmt: skip
        tree = worktrees.enter(repo, f'{agent["id"]}-1', boxed=False)
        tree.joinpath('w.txt').write_text('work')
        kept = self.client.delete(f'/api/agents/{agent["id"]}/').json()['kept']
        self.assertEqual(kept, [{'path': str(tree), 'branch': f'varic/{agent["id"]}-1'}])
