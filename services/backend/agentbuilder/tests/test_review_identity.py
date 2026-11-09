"""_github_token honors the project's review_identity: 'account' uses the project's
own token, 'bot' uses the varic-bot token, and NEITHER falls back to the other.

The chosen identity acts or the call fails. Both cross-identity fallbacks used to post
under a name the user did not choose, which is worse than an error because the wrong
name is already public before anyone notices."""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from ninja.errors import HttpError

from agentbuilder.api_workflow import _github_token
from devtools.factories import give_github, mkproject


class ReviewIdentityTokenTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create(username='dev')
        self.project = mkproject(name='p', owner=self.user, github_repo='o/r')

    def _with_project_token(self, token='ghp_proj'):
        give_github(self.project, token)

    # --- account (default) ---------------------------------------------------
    def test_account_uses_project_token(self):
        self._with_project_token()
        self.project.review_identity = 'account'
        self.assertEqual(_github_token(self.project), 'ghp_proj')

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_bot')
    def test_account_without_token_refuses_even_though_a_bot_token_exists(self):
        """'account' must never quietly post as varic-bot."""
        self.project.review_identity = 'account'
        with self.assertRaises(HttpError):
            _github_token(self.project)

    def test_account_without_token_or_bot_refuses(self):
        self.project.review_identity = 'account'
        with self.assertRaises(HttpError):
            _github_token(self.project)

    # --- bot -----------------------------------------------------------------
    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_bot')
    def test_bot_uses_bot_even_when_project_has_token(self):
        self._with_project_token()
        self.project.review_identity = 'bot'
        self.assertEqual(_github_token(self.project), 'ghp_bot')

    def test_bot_without_bot_token_refuses_even_though_a_project_token_exists(self):
        """'bot' must never quietly post as the human."""
        self._with_project_token()
        self.project.review_identity = 'bot'
        with self.assertRaises(HttpError):
            _github_token(self.project)

    def test_bot_without_bot_or_project_token_refuses(self):
        self.project.review_identity = 'bot'
        with self.assertRaises(HttpError):
            _github_token(self.project)

    def test_default_identity_is_account(self):
        self.assertEqual(self.project.review_identity, 'account')
