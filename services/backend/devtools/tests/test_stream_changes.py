"""The Changes pane's cloud endpoints: GET /streams/{id}/changes/ and .../changes/file/.

Every test mocks GitHubClient — nothing here touches the network. What is actually being
pinned down:

  - the diff DIRECTION (base = target/default, head = the stream's `base_branch`, which is
    the WORK branch despite its name). An inverted diff is plausible-looking and wrong.
  - that a GitHub failure degrades to state='unavailable' + remedy copy, never a 500.
  - that a SHIPPED stream says "already merged", not "nothing changed".
  - that the file fetch refuses to serve a patch from a head the caller never saw (409).
"""

from django.contrib.auth.models import User
from django.test import Client, TestCase

from agentbuilder.integrations.github import GitHubAccessError

from .. import api as devtools_api
from ..factories import mkproject
from ..github_compare_harness import _compare, _file, mock_github
from ..models import RunSession


class StreamChangesTest(TestCase):
    def setUp(self):
        devtools_api._stream_compare_cache.clear()
        self.user = User.objects.create_user('owner@example.com', password='x')
        self.project = mkproject(
            owner=self.user, name='P', github_repo='octo/hello', default_branch='main'
        )
        self.stream = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='S',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
        )
        self.stream.base_branch = f'runner/stream-{self.stream.id}'
        self.stream.save(update_fields=['base_branch'])
        self.client = Client()
        self.client.force_login(self.user)

    # ── helpers ──────────────────────────────────────────────────────────────
    def _changes(self, **params):
        params.setdefault('project_id', self.project.id)
        return self.client.get(f'/api/devtools/streams/{self.stream.id}/changes/', params)

    def _file_patch(self, **params):
        params.setdefault('project_id', self.project.id)
        return self.client.get(f'/api/devtools/streams/{self.stream.id}/changes/file/', params)

    def _mock_github(self, compare_result):
        return mock_github(self, compare_result)

    # ── ready ────────────────────────────────────────────────────────────────
    def test_ready_lists_files_with_mapped_status(self):
        cls = self._mock_github(
            _compare(
                [
                    _file('a.py', 'added', 10, 0),
                    _file('b.py', 'modified', 3, 4),
                    _file('c.py', 'removed', 0, 9),
                    _file('new.py', 'renamed', 1, 1, previous_filename='old.py'),
                    _file('copy.py', 'copied', 5, 0),
                    _file('img.png', 'modified', 0, 0, patch_text=None),
                ]
            )
        )
        resp = self._changes()
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()

        self.assertEqual(body['state'], 'ready')
        self.assertEqual(body['detail'], '')
        self.assertEqual(body['additions'], 19)
        self.assertEqual(body['deletions'], 14)
        self.assertEqual(body['head_sha'], 'headsha1')
        self.assertFalse(body['files_truncated'])
        self.assertEqual(
            body['compare_url'],
            f'https://github.com/octo/hello/compare/main...runner/stream-{self.stream.id}',
        )

        by_path = {f['path']: f for f in body['files']}
        self.assertEqual(by_path['a.py']['status'], 'added')
        self.assertEqual(by_path['c.py']['status'], 'removed')
        self.assertEqual(by_path['new.py']['status'], 'renamed')
        self.assertEqual(by_path['new.py']['old_path'], 'old.py')
        self.assertEqual(by_path['copy.py']['status'], 'added')  # GitHub 'copied' → ours
        self.assertTrue(by_path['a.py']['patch_available'])
        self.assertFalse(by_path['a.py']['binary'])
        # No patch + zero line counts is the only binary signature GitHub gives us.
        self.assertTrue(by_path['img.png']['binary'])
        self.assertFalse(by_path['img.png']['patch_available'])

        # THE trap: head is the stream's `base_branch` (the WORK branch), base is the target.
        cls.return_value.compare.assert_called_once_with(
            'octo/hello', 'main', f'runner/stream-{self.stream.id}'
        )
        self.assertEqual(body['base_ref'], 'main')
        self.assertEqual(body['head_ref'], f'runner/stream-{self.stream.id}')

    def test_non_default_target_branch_is_the_base(self):
        self.stream.target_branch = 'release/v2'
        self.stream.save(update_fields=['target_branch'])
        cls = self._mock_github(_compare([_file('a.py')]))
        body = self._changes().json()
        self.assertEqual(body['base_ref'], 'release/v2')
        cls.return_value.compare.assert_called_once_with(
            'octo/hello', 'release/v2', f'runner/stream-{self.stream.id}'
        )

    # ── empty / shipped / unavailable ────────────────────────────────────────
    def test_empty_when_compare_has_no_files(self):
        self._mock_github(_compare([]))
        body = self._changes().json()
        self.assertEqual(body['state'], 'empty')
        self.assertIn('not changed any files', body['detail'])
        self.assertEqual(body['files'], [])

    def test_shipped_stream_says_merged_not_empty(self):
        self.stream.merge_state = RunSession.MergeState.SHIPPED
        self.stream.status = RunSession.Status.CLOSED
        self.stream.save(update_fields=['merge_state', 'status'])
        cls = self._mock_github(_compare([_file('a.py')]))
        body = self._changes().json()
        self.assertEqual(body['state'], 'shipped')
        self.assertIn('already merged into main', body['detail'])
        self.assertTrue(body['compare_url'])
        # A shipped stream is an ff-only merge: the compare is knowably empty, so we do not
        # spend a GitHub call proving it.
        cls.return_value.compare.assert_not_called()

    def test_shipped_to_branch_names_the_branch(self):
        self.stream.target_branch = 'release/v2'
        self.stream.merge_state = RunSession.MergeState.SHIPPED_TO_BRANCH
        self.stream.save(update_fields=['target_branch', 'merge_state'])
        self._mock_github(_compare([]))
        body = self._changes().json()
        self.assertEqual(body['state'], 'shipped')
        self.assertIn('release/v2', body['detail'])

    def test_github_access_error_is_unavailable_not_500(self):
        self._mock_github(
            GitHubAccessError('compare octo/hello — GitHub cannot see that repository (404).')
        )
        resp = self._changes()
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['state'], 'unavailable')
        self.assertIn('GitHub cannot see', body['detail'])  # GitHub's own remedy copy survives
        self.assertEqual(body['files'], [])
        self.assertTrue(body['compare_url'])

    def test_no_repo_is_unavailable(self):
        self.project.github_repo = ''
        self.project.save(update_fields=['github_repo'])
        body = self._changes().json()
        self.assertEqual(body['state'], 'unavailable')
        self.assertIn('No GitHub repository', body['detail'])
        self.assertEqual(body['compare_url'], '')

    # ── caps ─────────────────────────────────────────────────────────────────
    def test_file_cap_truncates_at_300(self):
        self._mock_github(_compare([_file(f'f{i}.py') for i in range(400)]))
        body = self._changes().json()
        self.assertEqual(len(body['files']), 300)
        self.assertTrue(body['files_truncated'])
        self.assertEqual(body['files_total'], 400)  # the true count, not the clipped list's
        self.assertEqual(body['additions'], 400)  # totals count every file GitHub returned

    # ── the file patch ───────────────────────────────────────────────────────
    def test_file_patch_returns_the_hunk(self):
        self._mock_github(_compare([_file('src/deep/a.py', patch_text='@@ -1 +1 @@\n-x\n+y')]))
        resp = self._file_patch(path='src/deep/a.py', head_sha='headsha1')
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['path'], 'src/deep/a.py')
        self.assertEqual(body['patch'], '@@ -1 +1 @@\n-x\n+y')
        self.assertFalse(body['truncated'])
        self.assertEqual(body['head_sha'], 'headsha1')

    def test_file_patch_409s_on_stale_head_sha(self):
        self._mock_github(_compare([_file('a.py')], head_sha='newsha'))
        resp = self._file_patch(path='a.py', head_sha='oldsha')
        self.assertEqual(resp.status_code, 409)
        body = resp.json()
        self.assertEqual(body['head_sha'], 'newsha')  # the client can reload straight to it
        self.assertIn('changed while you were looking', body['detail'])

    def test_file_patch_without_head_sha_skips_the_check(self):
        self._mock_github(_compare([_file('a.py')], head_sha='newsha'))
        self.assertEqual(self._file_patch(path='a.py').status_code, 200)

    def test_file_patch_truncates_a_huge_patch(self):
        self._mock_github(_compare([_file('big.py', patch_text='+x\n' * 200_000)]))
        body = self._file_patch(path='big.py').json()
        self.assertTrue(body['truncated'])
        self.assertIn('diff truncated', body['patch'])
        self.assertLess(len(body['patch']), 400_200)

    def test_file_patch_github_failure_is_502_never_409(self):
        """409 means exactly one thing on this endpoint — stale head. A GitHub/credential
        refusal must not borrow it, or a client that reloads on 409 spins forever."""
        self._mock_github(
            GitHubAccessError('compare octo/hello — GitHub rejected the sign-in (401).')
        )
        resp = self._file_patch(path='a.py', head_sha='headsha1')
        self.assertEqual(resp.status_code, 502)

    def test_file_patch_404s_for_unknown_path(self):
        self._mock_github(_compare([_file('a.py')]))
        resp = self._file_patch(path='nope.py')
        self.assertEqual(resp.status_code, 404)
        self.assertIn('not part of', resp.json()['detail'])

    def test_file_patch_404s_for_a_binary_file(self):
        self._mock_github(_compare([_file('img.png', additions=0, deletions=0, patch_text=None)]))
        resp = self._file_patch(path='img.png')
        self.assertEqual(resp.status_code, 404)
        self.assertIn('binary', resp.json()['detail'])

    # ── caching ──────────────────────────────────────────────────────────────
    def test_compare_is_fetched_once_and_refresh_bypasses(self):
        cls = self._mock_github(_compare([_file('a.py')]))
        self._changes()
        self._file_patch(path='a.py')
        self._changes()
        # One compare feeds all three reads — the whole reason the file endpoint is not a
        # per-file GitHub call.
        self.assertEqual(cls.return_value.compare.call_count, 1)
        self._changes(refresh='true')
        self.assertEqual(cls.return_value.compare.call_count, 2)

    # ── access ───────────────────────────────────────────────────────────────
    def test_other_users_project_is_404(self):
        other = User.objects.create_user('other@example.com', password='x')
        c = Client()
        c.force_login(other)
        resp = c.get(
            f'/api/devtools/streams/{self.stream.id}/changes/', {'project_id': self.project.id}
        )
        self.assertEqual(resp.status_code, 404)
