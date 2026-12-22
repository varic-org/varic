"""What a GitHub App grant lists: every installation, paged, trimmed to the picker's row.

infra/scripts/backend_tests.sh agentbuilder.tests.test_github_app_listing
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from agentbuilder.github_app import (
    INSTALLATIONS_MAX,
    REPOS_MAX_PAGES,
    GitHubOAuthError,
    GitHubTokenRevoked,
    granted_repositories,
    installation_repositories,
)


class _Resp:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload


def _repo(name, private=False, push=True):
    return {'full_name': name, 'private': private, 'description': 'x', 'id': 1,
            'permissions': {'push': push, 'pull': True}}  # fmt: skip


GET = 'agentbuilder.github_app.requests.get'


class InstallationRepositories(SimpleTestCase):
    def test_pages_until_a_short_page(self):
        pages = [
            _Resp(200, {'repositories': [_repo(f'o/r{i}') for i in range(100)]}),
            _Resp(200, {'repositories': [_repo('o/last', private=True, push=False)]}),
        ]
        with patch(GET, side_effect=pages) as get:
            repos = installation_repositories('ghu_t', 77)
        self.assertEqual(len(repos), 101)
        self.assertEqual(repos[-1], {'full_name': 'o/last', 'private': True, 'push': False})
        self.assertEqual([c.kwargs['params']['page'] for c in get.call_args_list], [1, 2])

    def test_the_page_walk_is_bounded(self):
        pages = [
            _Resp(200, {'repositories': [_repo(f'o/p{p}r{i}') for i in range(100)]})
            for p in range(REPOS_MAX_PAGES + 2)
        ]
        with patch(GET, side_effect=pages) as get:
            repos = installation_repositories('ghu_t', 77)
        self.assertEqual(get.call_count, REPOS_MAX_PAGES)
        self.assertEqual(len(repos), REPOS_MAX_PAGES * 100)

    def test_a_401_is_revoked_and_a_500_is_not(self):
        with patch(GET, return_value=_Resp(401)), self.assertRaises(GitHubTokenRevoked):
            installation_repositories('ghu_t', 77)
        with patch(GET, return_value=_Resp(500)), self.assertRaises(GitHubOAuthError) as caught:
            installation_repositories('ghu_t', 77)
        self.assertNotIsInstance(caught.exception, GitHubTokenRevoked)


class GrantedRepositories(SimpleTestCase):
    def test_every_installation_is_walked_and_a_repo_is_listed_once(self):
        by_install = {
            1: [{'full_name': 'me/a'}],
            2: [{'full_name': 'org/b'}, {'full_name': 'me/a'}],
        }
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=[1, 2]),
            patch(
                'agentbuilder.github_app.installation_repositories',
                side_effect=lambda token, i: by_install[i],
            ),
        ):
            ids, repos = granted_repositories('ghu_t')
        self.assertEqual(ids, [1, 2])
        self.assertEqual([r['full_name'] for r in repos], ['me/a', 'org/b'])

    def test_the_installation_walk_is_bounded(self):
        ids = list(range(INSTALLATIONS_MAX + 3))
        with (
            patch('agentbuilder.github_app.user_installation_ids', return_value=ids),
            patch('agentbuilder.github_app.installation_repositories', return_value=[]) as walk,
        ):
            granted_repositories('ghu_t')
        self.assertEqual(walk.call_count, INSTALLATIONS_MAX)
