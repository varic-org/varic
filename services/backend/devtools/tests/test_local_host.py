"""What the desktop app asks for to start its runners: each project on this computer, its
folder and its runner token. Opened by the token the app started the server with, and by
nothing else; on hosted the route does not exist.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_local_host     # the route
    infra/scripts/backend_tests.sh devtools.tests.test_local_host            # its absence

Like `local-session`, the route is registered at import only when `VARIC_HOST_TOKEN` is
set, so the profile the suite booted with decides which half runs.
"""

from unittest import skipIf, skipUnless

from django.conf import settings
from django.test import override_settings, tag

from ..models import Project, RunnerToken
from .test_local_box import _Create

URL = '/api/devtools/host/local-projects/'
TOKEN = getattr(settings, 'VARIC_HOST_TOKEN', '')


@tag('desktop')
@skipUnless(TOKEN, 'desktop profile only: hosted has no VARIC_HOST_TOKEN')
@override_settings(BOX_RPC_TRANSPORT='inproc')
class LocalProjects(_Create):
    def ask(self, client=None, **headers):
        headers = headers or {'HTTP_X_VARIC_HOST_TOKEN': TOKEN}
        return (client or self.client_class()).get(URL, **headers)

    def test_a_project_created_from_a_folder_is_listed_with_a_token_the_runner_can_use(self):
        pid = self.create(repo_path=str(self.repo)).json()['id']
        res = self.ask()
        self.assertEqual(res.status_code, 200, res.content)
        (row,) = res.json()
        self.assertEqual(set(row), {'id', 'repo_path', 'runner_token'})
        self.assertEqual((row['id'], row['repo_path']), (pid, str(self.repo)))
        self.assertEqual(row['runner_token'], RunnerToken.objects.get(project_id=pid).token)
        creds = self.client_class().get(
            '/api/devtools/runner/next-scan/', HTTP_AUTHORIZATION=f'Bearer {row["runner_token"]}'
        )
        self.assertIn(creds.status_code, (200, 204))
        # Asked again: the same token, not a new one each launch.
        self.assertEqual(self.ask().json(), [row])

    def test_only_projects_that_run_here_are_listed(self):
        here = self.create(repo_path=str(self.repo)).json()['id']
        self.create(name='No folder')
        self.create(name='Cloud', execution_mode='cloud', github_repo='https://github.com/o/r')
        gone = self.create(name='Deleted', repo_path=str(self.repo)).json()['id']
        Project.objects.filter(pk=gone).update(deleted_at='2026-01-01T00:00:00Z')
        self.assertEqual([row['id'] for row in self.ask().json()], [here])

    def test_without_the_apps_token_it_is_403_whoever_is_signed_in(self):
        self.create(repo_path=str(self.repo))
        wrong = [
            {'HTTP_X_UNRELATED': '1'},
            {'HTTP_X_VARIC_HOST_TOKEN': ''},
            {'HTTP_X_VARIC_HOST_TOKEN': TOKEN[:-1]},
            {'HTTP_X_VARIC_HOST_TOKEN': TOKEN + 'x'},
            {'HTTP_X_VARIC_HOST_TOKEN': 'tökén'},  # not ASCII: must be a 403, not a 500
            {'HTTP_AUTHORIZATION': f'Bearer {TOKEN}'},
        ]
        for headers in wrong:
            # `self.client` is signed in: a session alone must not open it.
            for client in (self.client, self.client_class()):
                with self.subTest(headers=headers):
                    res = self.ask(client, **headers)
                    self.assertEqual(res.status_code, 403)
                    self.assertNotIn('runner_token', res.content.decode())

    def test_it_is_a_read(self):
        self.assertEqual(
            self.client_class().post(URL, HTTP_X_VARIC_HOST_TOKEN=TOKEN).status_code, 405
        )


@skipIf(TOKEN, 'hosted profile only')
class NoSuchRouteOnHosted(_Create):
    def test_the_path_is_a_404_with_or_without_a_token(self):
        for headers in ({}, {'HTTP_X_VARIC_HOST_TOKEN': 'x' * 64}):
            self.assertEqual(self.client.get(URL, **headers).status_code, 404)

    def test_setting_the_token_later_does_not_open_it(self):
        with override_settings(VARIC_HOST_TOKEN='x' * 64):
            res = self.client.get(URL, HTTP_X_VARIC_HOST_TOKEN='x' * 64)
        self.assertEqual(res.status_code, 404)
