"""`MODEL_ACCESS_SUBSCRIPTION_STORE` off on a team server: the hosted setting.

No Claude subscription token is accepted or served, and no project can choose the
subscription. `test_model_access.py` is the same surface on the desktop with it on.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_model_access_store
"""

from django.test import override_settings

from .. import api
from ..credresolve import preferred_rows
from ..models import Project
from .test_model_access import API_KEY, KEY, SUBSCRIPTION, TOKEN, _Base


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False, BOX_RPC_TRANSPORT='redis')
class WithTheStoreOffNoTokenIsAcceptedOrServed(_Base):
    MESSAGE = 'does not store Claude subscription tokens'
    HERE = False

    def stuffed(self, project):
        """A token on the row by some road other than the API: a database restored from a
        machine where the store was on, or the setting turned off again."""
        with override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True):
            super().stuffed(project)

    def test_a_put_of_the_token_is_a_409_and_stores_nothing(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        resp = self.put_credentials(
            project, claude_oauth_token=TOKEN, anthropic_key=KEY, github_repo='octo/other'
        )
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn(self.MESSAGE, resp.json()['detail'])
        self.assertEqual(preferred_rows(project, 'anthropic'), [])
        project.refresh_from_db()
        self.assertEqual(project.github_repo, 'octo/hello')

    def test_a_stored_token_alone_is_no_credential_at_all(self):
        project = self.project('cloud', SUBSCRIPTION, repo='octo/hello')
        self.stuffed(project)
        self.assertEqual(self.c4(project).status_code, 404)
        self.assertFalse(self.status(project)['subscription_set'])
        self.assertFalse(api._credentials_valid(project))

    def test_a_team_project_cannot_choose_the_subscription(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        resp = self.patch(project, model_access='subscription')
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('A team project uses an Anthropic API key.', resp.json()['detail'])
        project.refresh_from_db()
        self.assertEqual(project.model_access, API_KEY)
        created = self.json(
            'post',
            '/api/devtools/projects/',
            {'name': 'p', 'github_repo': 'octo/two', 'model_access': 'subscription'},
        )
        self.assertEqual(created.status_code, 409, created.content)
        self.assertFalse(Project.objects.filter(github_repo='octo/two').exists())

    def test_clearing_a_token_that_is_there_still_works(self):
        project = self.project('cloud', SUBSCRIPTION, repo='octo/hello')
        self.stuffed(project)
        self.assertEqual(self.put_credentials(project, clear=['subscription']).status_code, 200)
        self.assertEqual(preferred_rows(project, 'anthropic'), [])
