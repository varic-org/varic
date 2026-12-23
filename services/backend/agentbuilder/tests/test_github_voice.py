"""What Varic writes into a pull request goes out as whoever the workspace chose, and a verdict
is always the connected account's.

GitHub is a fake at `requests`' own edge (`devtools.tests.test_varic_github.FakeGitHub`), so
each post is asserted by the token it was sent with.
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from devtools import local_box
from devtools.factories import give_github, mkproject
from devtools.models import Workspace
from devtools.tests.test_varic_github import APP, APP_ON, OWN, FakeGitHub

from ..github_voice import IDENTITY_CONNECTION, IDENTITY_VARIC, LEAD, REFUSED, byline
from ..integrations.github import GitHubError
from ..run_builder import _github_connector

COMMENT = ('post_comment', {'repo': 'acme/web', 'number': 7, 'body': 'hi'})
REPLY = ('reply_comment', {'repo': 'acme/web', 'number': 7, 'comment_id': 3, 'body': 'done'})


def review(event):
    return 'post_review', {'repo': 'acme/web', 'number': 7, 'event': event, 'body': 'b'}


class Hub(FakeGitHub):
    """`refuses`: what GitHub answers a post made with Varic's token."""

    refuses = None

    def answer(self, path):
        if path.endswith(('/comments', '/replies', '/reviews')):
            varic = self.calls[-1][2] == APP
            return (self.refuses, {'message': 'no'}) if varic and self.refuses else (201, {'id': 1})
        if path.endswith('/merges'):
            return 201, {'sha': 'abc'}
        return super().answer(path)

    def posts(self):
        return [c[2] for c in self.calls if c[1].endswith(('/comments', '/replies', '/reviews'))]


@tag('desktop')
@override_settings(**APP_ON)
class GitHubVoiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ada', 'ada@acme.test', 'pw')
        self.project = mkproject(owner=self.user, name='p', github_repo='acme/web')
        give_github(self.project, OWN)
        self.hub = Hub()
        for edge in (
            patch(
                'requests.sessions.Session.request', lambda _s, *a, **kw: self._request(*a, **kw)
            ),
            patch.object(local_box, 'on_this_computer', return_value=False),
        ):
            edge.start()
            self.addCleanup(edge.stop)
        self.connector = _github_connector(self.project, posts_a_review=True)

    def _request(self, method, url, **kw):
        return self.hub.request(method=method, url=url, **kw)

    def test_comments_replies_and_plain_reviews_are_varics(self):
        for action in (COMMENT, REPLY, review('COMMENT')):
            with self.subTest(action[0]):
                self.hub.calls.clear()
                self.connector.execute_action(*action)
                self.assertEqual(self.hub.posts(), [APP])
                self.assertEqual(byline(self.connector), {'posted_as': IDENTITY_VARIC})

    def test_a_verdict_is_always_the_connected_accounts(self):
        """Or anyone could have Varic approve the pull request they wrote themselves."""
        for event in ('APPROVE', 'REQUEST_CHANGES'):
            with self.subTest(event):
                self.hub.calls.clear()
                self.connector.execute_action(*review(event))
                self.assertEqual([c[2] for c in self.hub.calls], [OWN])
                self.assertEqual(byline(self.connector), {'posted_as': IDENTITY_CONNECTION})

    def test_not_installed_posts_from_the_connected_account_and_says_why(self):
        self.hub.installation = None
        self.connector.execute_action(*COMMENT)
        self.assertEqual(self.hub.posts(), [OWN])
        self.assertEqual(
            byline(self.connector),
            {
                'posted_as': IDENTITY_CONNECTION,
                'posted_as_note': f'{LEAD} Varic isn’t installed on this repository.',
            },
        )

    def test_turned_away_as_varic_posts_once_from_the_connected_account(self):
        self.hub.refuses = 403
        self.connector.execute_action(*COMMENT)
        self.assertEqual(self.hub.posts(), [APP, OWN])
        self.assertEqual(byline(self.connector)['posted_as_note'], f'{LEAD} {REFUSED}')
        self.connector.execute_action(*REPLY)
        self.assertEqual(self.hub.posts(), [APP, OWN, OWN])

    def test_a_post_that_may_have_landed_is_never_sent_again(self):
        for status in (422, 500, 502):
            with self.subTest(status):
                self.hub.calls.clear()
                self.hub.refuses = status
                with self.assertRaises(GitHubError):
                    self.connector.execute_action(*COMMENT)
                self.assertEqual(self.hub.posts(), [APP])

    def test_a_repository_the_project_cannot_push_to_is_not_spoken_in_as_varic(self):
        self.connector.execute_action('post_comment', {**COMMENT[1], 'repo': 'other/secret'})
        self.assertEqual((self.hub.posts(), self.hub.mints()), ([OWN], []))

    def test_the_connected_account_choice_never_asks_for_varic(self):
        Workspace.objects.update(github_identity='account')
        self.project.refresh_from_db()
        _github_connector(self.project, posts_a_review=True).execute_action(*COMMENT)
        self.assertEqual([c[2] for c in self.hub.calls], [OWN])

    def test_this_computer_posts_from_the_connected_account_and_says_nothing(self):
        with patch.object(local_box, 'on_this_computer', return_value=True):
            self.connector.execute_action(*COMMENT)
        self.assertEqual(self.hub.posts(), [OWN])
        self.assertEqual(byline(self.connector), {'posted_as': IDENTITY_CONNECTION})

    def test_everything_that_is_not_a_post_is_the_projects_own(self):
        _github_connector(self.project).execute_action(
            'reply_comment', {'repo': 'acme/web', 'number': 7, 'comment_id': 9, 'body': 'ok'}
        )
        self.assertEqual([c[2] for c in self.hub.calls], [OWN])
