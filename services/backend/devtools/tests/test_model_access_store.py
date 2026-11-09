"""`MODEL_ACCESS_SUBSCRIPTION_STORE` off: the hosted setting.

No Claude subscription token is accepted or served, and a cloud project cannot choose the
subscription; a local project answers `runner/credentials/` exactly as it did before
`Project.model_access` existed. `test_model_access.py` is the same surface with it on.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_model_access_store
"""

from django.test import override_settings

from .. import api
from ..credresolve import preferred_rows
from ..factories import give_anthropic, give_github
from ..models import Project
from .test_model_access import API_KEY, KEY, SUBSCRIPTION, TOKEN, _Base


@override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False)
class WithTheStoreOffNoTokenIsAcceptedOrServed(_Base):
    """The hosted setting: what `runner/credentials/` answers is what it answered before
    `Project.model_access` existed."""

    MESSAGE = 'does not store Claude subscription tokens'
    HERE = False

    def stuffed(self, project):
        """A token on the row by some road other than the API: a database restored from a
        machine where the store was on, or the setting turned off again."""
        with override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True):
            super().stuffed(project)

    def test_a_put_of_the_token_is_a_409_and_stores_nothing(self):
        for mode, access in (('local', SUBSCRIPTION), ('cloud', API_KEY)):
            with self.subTest(mode=mode):
                project = self.project(mode, access, repo='octo/hello')
                resp = self.put_credentials(
                    project, claude_oauth_token=TOKEN, anthropic_key=KEY, github_repo='octo/other'
                )
                self.assertEqual(resp.status_code, 409, resp.content)
                self.assertIn(self.MESSAGE, resp.json()['detail'])
                self.assertEqual(preferred_rows(project, 'anthropic'), [])
                project.refresh_from_db()
                self.assertEqual(project.github_repo, 'octo/hello')

    def test_a_local_project_answers_subscription_and_a_null_token_as_it_always_did(self):
        project = self.project('local', SUBSCRIPTION)
        give_github(project, 'ghp_x')
        give_anthropic(project, KEY)
        self.stuffed(project)
        resp = self.c4(project)
        self.assertEqual(
            resp.json(),
            {
                'github_token': 'ghp_x',
                'anthropic_key': KEY,
                'provider_keys': {'anthropic': KEY},
                'github_repo': '',
                'default_branch': 'main',
                'auth_mode': 'subscription',
                'oauth_token': None,
                'llm_base_urls': {},
                'endpoint': {},
                'codex_auth': '',
            },
        )
        self.assertNotIn(TOKEN, resp.content.decode())

    def test_a_stored_token_alone_is_no_credential_at_all(self):
        project = self.project('local', SUBSCRIPTION)
        self.stuffed(project)
        self.assertEqual(self.c4(project).status_code, 404)
        self.assertFalse(self.status(project)['subscription_set'])
        self.assertFalse(api._credentials_valid(project))

    def test_a_cloud_project_cannot_choose_the_subscription(self):
        project = self.project('cloud', API_KEY, repo='octo/hello')
        resp = self.patch(project, model_access='subscription')
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('A cloud project uses an Anthropic API key.', resp.json()['detail'])
        project.refresh_from_db()
        self.assertEqual(project.model_access, API_KEY)
        created = self.json(
            'post',
            '/api/devtools/projects/',
            {'name': 'p', 'github_repo': 'octo/two', 'model_access': 'subscription'},
        )
        self.assertEqual(created.status_code, 409, created.content)
        self.assertFalse(Project.objects.filter(github_repo='octo/two').exists())

    def test_a_local_project_still_chooses_either(self):
        project = self.project('local', SUBSCRIPTION)
        self.assertEqual(self.patch(project, model_access='api_key').status_code, 200)
        self.assertEqual(self.patch(project, model_access='subscription').status_code, 200)

    def test_clearing_a_token_that_is_there_still_works(self):
        project = self.project('local', SUBSCRIPTION)
        self.stuffed(project)
        self.assertEqual(self.put_credentials(project, clear=['subscription']).status_code, 200)
        self.assertEqual(preferred_rows(project, 'anthropic'), [])
