"""What the hosted server refuses because it belongs on the person's own computer.

  * a project with no repository: a folder project lives in a personal workspace on the
    desktop app, and a team project is cloned from its repository;
  * a ChatGPT sign-in, at workspace or project scope: like the Claude subscription it is
    "just me, on this computer" (`PERSONAL_LOGINS_STORE`).

The desktop profile (`local_box.on_this_computer()`, the store on) is unchanged.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_hosted_refusals
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from .. import agents_chatgpt
from ..api.workspaces import ensure_first_workspace
from ..factories import mkproject
from ..models import ChatGptLogin, Project

CHATGPT_SENTENCE = (
    'ChatGPT sign-in is kept on your own computer: add it in the Varic desktop app '
    'under "Just me, on this computer".'
)


@override_settings(BOX_RPC_TRANSPORT='redis', PERSONAL_LOGINS_STORE=False)
class HostedRefuses(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)
        self.workspace = ensure_first_workspace(self.user)

    def test_a_local_project_create_is_a_400_and_leaves_nothing(self):
        r = self.client.post(
            '/api/devtools/projects/',
            {'name': 'Mine', 'rulebook_enabled': False},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn('github_repo is required for team projects', r.content.decode())
        self.assertFalse(Project.objects.exists())

    def test_a_workspace_chatgpt_sign_in_is_a_400(self):
        with mock.patch('subprocess.Popen') as popen:
            r = self.client.post(f'/api/devtools/workspaces/{self.workspace.id}/chatgpt/login/')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()['detail'], CHATGPT_SENTENCE)
        popen.assert_not_called()
        self.assertFalse(ChatGptLogin.objects.exists())

    def test_a_chatgpt_sign_in_stored_before_is_never_spent(self):
        from .. import agents_login, execution
        from ..credresolve import chatgpt_auth_for, held_providers
        from ..models import ProjectCredential, WorkspaceCredential

        project = mkproject(owner=self.user, name='P')
        for row in (
            ProjectCredential.objects.create(project=project),
            WorkspaceCredential.objects.get_or_create(workspace=self.workspace)[0],
        ):
            row.chatgpt_auth = '{"tokens": {}}'
            row.save()
        project.refresh_from_db()
        self.assertEqual(chatgpt_auth_for(project), '')
        self.assertEqual(chatgpt_auth_for(None, workspace=self.workspace), '')
        self.assertNotIn('openai', held_providers(project))
        ctx = execution.Context(self.workspace, project, None)
        self.assertIsNone(agents_login.for_box(ctx, 'openai', renew=False))

    def test_a_project_chatgpt_sign_in_is_a_400(self):
        project = mkproject(owner=self.user, name='P')
        with mock.patch('subprocess.Popen') as popen:
            r = self.client.post(f'/api/agents/chatgpt/login/?project_id={project.id}')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()['detail'], CHATGPT_SENTENCE)
        popen.assert_not_called()


@override_settings(BOX_RPC_TRANSPORT='inproc', PERSONAL_LOGINS_STORE=True)
class DesktopUnchanged(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw')
        self.client.force_login(self.user)

    def test_a_chatgpt_sign_in_reaches_the_cli(self):
        project = mkproject(owner=self.user, name='P')
        with mock.patch('agents_core.harnesses.command', side_effect=OSError('no codex')):
            with self.assertRaisesMessage(ValueError, 'needs the codex CLI'):
                agents_chatgpt.start(project)
