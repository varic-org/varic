"""The page the Install button opens: the repository's own account on GitHub, never a choice of one.

infra/scripts/backend_tests_sqlite.sh devtools.tests.test_varic_install_page
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from ..factories import give_github, mkproject
from .test_varic_github import APP_ON, OWN, FakeGitHub


@tag('desktop')
@override_settings(**APP_ON)
class InstallPageTests(TestCase):
    def setUp(self):
        user = User.objects.create_user('ada', 'ada@acme.test', 'pw')
        self.project = mkproject(owner=user, name='p', github_repo='acme/web')
        give_github(self.project, OWN)
        self.hub = FakeGitHub()
        edge = patch('requests.sessions.Session.request', lambda _s, **kw: self.hub.request(**kw))
        edge.start()
        self.addCleanup(edge.stop)
        self.client.force_login(user)

    def install_page(self):
        return self.client.get(f'/api/devtools/projects/{self.project.id}/varic-on-github/install/')

    @override_settings(GITHUB_APP_SLUG='varic-app')
    def test_install_opens_the_repositorys_own_account_with_it_picked(self):
        url = self.install_page().json()['url']
        self.assertTrue(url.startswith('https://github.com/apps/varic-app/installations/new/'), url)
        self.assertIn('suggested_target_id=55&repository_ids%5B%5D=11&', url)

    def test_an_account_with_the_app_opens_where_its_repositories_are_chosen(self):
        self.hub.settings = 'https://github.com/organizations/acme/settings/installations/7'
        self.assertEqual(self.install_page().json()['url'], self.hub.settings)

    def test_no_install_page_for_a_repository_the_project_cannot_push_to(self):
        """Or any name typed into a project would say whether its owner uses Varic."""
        self.hub.push_status = 403
        self.assertEqual(self.install_page().status_code, 409)
        self.assertFalse([c for c in self.hub.calls if '/users/' in c[1]])
