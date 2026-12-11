"""A repository with more branches than GitHub's list holds (2026-12-10): its default `master`
sorted past the first 300 names, was refused as "not a branch", and the question looped.

A list that stopped at its cap proves nothing about a name missing from it: GitHub's own
default is taken, and a typed name is looked up by name.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_branch_big_repo
"""

from unittest import mock

from django.test import TestCase

from .. import repo_branches
from . import test_setup_branch as base
from .test_setup_cloud import _cage_on, _github_ok

FIRST_300 = [f'a-{i:03d}' for i in range(300)]


def _big(default='master', search=None):
    """GitHub answers: the default, a capped list without it, and a name search."""

    def fetch(project, refresh=False, *, query=''):
        if query:
            if search is None:
                return repo_branches.BranchFetch([], False, 'unreachable')
            return repo_branches.BranchFetch([n for n in search if query in n], True, None)
        return repo_branches.BranchFetch(list(FIRST_300), False, None)

    return (
        mock.patch.object(repo_branches, 'default_of', return_value=default),
        mock.patch.object(repo_branches, 'fetch', side_effect=fetch),
    )


class BigRepoBranchTest(TestCase):
    setUp = base.SetupBranchTest.setUp

    def _big_post(self, body, **kw):
        a, b = _big(**kw)
        with _cage_on(), _github_ok(), a, b:
            return self.client.post(
                f'/api/devtools/setup/capture/?project_id={self.project.id}',
                data=body,
                content_type='application/json',
            )

    def test_yes_to_githubs_default_past_the_cap_starts_the_run(self):
        ask = self._big_post({}).json()['asks'][0]
        self.assertIn('Is `master` your main branch?', ask['question'])
        r = self._big_post({'answer': {'id': ask['id'], 'value': 'Yes, use `master`'}})
        self.assertEqual(r.json().get('state'), 'queued', r.json())
        self.project.refresh_from_db()
        self.assertEqual(self.project.default_branch, 'master')
        self.assertIsNotNone(self.project.branch_confirmed_at)

    def test_a_typed_branch_past_the_cap_is_found_by_name(self):
        ask = self._big_post({}).json()['asks'][0]
        value = {'id': ask['id'], 'value': 'release/2026'}
        r = self._big_post({'answer': value}, search=['release/2026', 'release/2026-hotfix'])
        self.assertEqual(r.json().get('state'), 'queued', r.json())
        self.project.refresh_from_db()
        self.assertEqual(self.project.default_branch, 'release/2026')

    def test_a_typed_name_the_search_does_not_find_is_asked_again(self):
        ask = self._big_post({}).json()['asks'][0]
        r = self._big_post({'answer': {'id': ask['id'], 'value': 'nope'}}, search=['main'])
        self.assertIn('`nope` is not a branch of acme/acme.', r.json()['asks'][0]['question'])

    def test_a_confirmed_branch_past_the_cap_is_not_asked_again(self):
        ask = self._big_post({}).json()['asks'][0]
        self._big_post({'answer': {'id': ask['id'], 'value': 'Yes, use `master`'}})
        r = self._big_post({})
        self.assertNotIn('asks', r.json())
