from django.contrib.auth.models import User
from django.test import TestCase, tag

from ..factories import mkproject
from ..harness.no_chat import without_chat


@tag('desktop')
class StreamTargetBranchTest(TestCase):
    """A workstream's target and work branch at creation."""

    def setUp(self):
        self.user = User.objects.create_superuser('fb3_user', 'fb3@test.com', 'pw')
        # default_branch 'main'
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)
        without_chat(self)

    def _post(self, path, data):
        return self.client.post(
            f'{path}?project_id={self.project.id}', data=data, content_type='application/json'
        )

    # ── a workstream on a branch the user already owns ──────────────────────────
    def test_work_branch_becomes_the_streams_branch(self):
        r = self._post('/api/devtools/streams/', {'name': 'A', 'work_branch': 'feat/mine'})
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body['base_branch'], 'feat/mine')
        self.assertTrue(body['user_owned_branch'])

    def test_omitting_work_branch_mints_a_readable_name(self):
        r = self._post('/api/devtools/streams/', {'name': 'Checkout redesign'})
        body = r.json()
        self.assertEqual(body['base_branch'], f'runner/feat/checkout-redesign-s{body["id"]}')
        self.assertFalse(body['user_owned_branch'])

    def test_an_unsluggable_stream_name_mints_the_id_only_name(self):
        """Emoji/blank/non-latin names slug to '': the branch is named by the id alone."""
        r = self._post('/api/devtools/streams/', {'name': '🎉'})
        body = r.json()
        self.assertEqual(body['base_branch'], f'runner/stream-{body["id"]}')

    def test_two_streams_with_one_name_get_different_branches(self):
        """The id suffix is the only thing standing between two sessions and one branch —
        `worktree add -B` force-moves the ref and the PR dedupe is by bare name."""
        a = self._post('/api/devtools/streams/', {'name': 'Checkout redesign'}).json()
        b = self._post('/api/devtools/streams/', {'name': 'Checkout redesign'}).json()
        self.assertNotEqual(a['base_branch'], b['base_branch'])

    def test_work_branch_equal_to_the_resolved_target_is_refused(self):
        r = self._post('/api/devtools/streams/', {'name': 'C', 'work_branch': 'main'})
        self.assertEqual(r.status_code, 422, r.content)
        r = self._post(
            '/api/devtools/streams/',
            {'name': 'D', 'work_branch': 'epic/x', 'target_branch': 'epic/x'},
        )
        self.assertEqual(r.status_code, 422, r.content)

    def test_work_branch_that_is_an_existing_varic_branch_is_refused(self):
        """`git worktree add -B` force-moves the ref, so two sessions on one name would rewind
        one session's commits and share one pull request."""
        taken = self._post('/api/devtools/streams/', {'name': 'Checkout redesign'}).json()
        r = self._post('/api/devtools/streams/', {'name': 'E', 'work_branch': taken['base_branch']})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(taken['base_branch'], r.json()['detail'])

    def test_a_free_runner_prefixed_branch_is_accepted(self):
        """A name nothing has minted is the user's to pick, whatever it starts with."""
        r = self._post(
            '/api/devtools/streams/', {'name': 'E', 'work_branch': 'runner/mine-by-hand'}
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['base_branch'], 'runner/mine-by-hand')
        self.assertTrue(r.json()['user_owned_branch'])

    def test_a_work_branch_git_would_reject_is_refused(self):
        """A name git rejects would fail at `git worktree add`, after the work started."""
        for bad in ('has space', 'feat.lock', 'trailing.', '-leading', 'a//b'):
            with self.subTest(branch=bad):
                r = self._post('/api/devtools/streams/', {'name': 'E', 'work_branch': bad})
                self.assertEqual(r.status_code, 422, r.content)

    # ── create + StreamOut fields ────────────────────────────────────────────────
    def test_create_persists_target_and_streamout(self):
        r = self._post('/api/devtools/streams/', {'name': 'F', 'target_branch': 'epic/x'})
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body['target_branch'], 'epic/x')
        self.assertEqual(body['default_branch'], 'main')
        self.assertTrue(body['is_branch_target'])
        # target == default collapses to blank / not-a-branch-target
        d = self._post('/api/devtools/streams/', {'name': 'P', 'target_branch': 'main'}).json()
        self.assertFalse(d['is_branch_target'])

    def test_invalid_target_422(self):
        r = self._post('/api/devtools/streams/', {'name': 'B', 'target_branch': 'has space'})
        self.assertEqual(r.status_code, 422, r.content)

    def test_target_immutable_on_patch(self):
        s = self._post('/api/devtools/streams/', {'name': 'F', 'target_branch': 'epic/x'}).json()
        r = self.client.patch(
            f'/api/devtools/streams/{s["id"]}/?project_id={self.project.id}',
            data={'name': 'F2', 'target_branch': 'other'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['target_branch'], 'epic/x')  # target unchanged
