"""FB-27 Phase 4: a stream's work branch changes hands after creation (cloud plane).

The AUTHORITATIVE half of the twin — `orchestrator/tests/test_streams_adoption.py` asserts
the same rules against the local orchestrator, and the backend wins when the two disagree.

The load-bearing case is `test_an_adopted_lane_is_withheld_from_a_runner_without_the_capability`
and its merge-op sibling: the `user-branch` handshake was designed for streams created
user-owned, and one that flips MID-LIFE has to be withheld by exactly the same rule. A runner
that misses the flip runs `git worktree add -B` on a branch the user has commits on, and
`-B` resets the ref — on a throwaway cloud clone, with no reflog the user can reach.

Backend tests need the Postgres test DB (`manage.py test devtools`); preflight runs this
module through `infra/scripts/backend_tests.sh`.
"""

from django.contrib.auth.models import User
from django.test import TestCase, tag

from ..factories import mkproject
from ..models import DevToolsTicket, Run, RunnerToken, RunSession


@tag('desktop')
class StreamBranchAdoptionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('adopt_user', 'adopt@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.client.force_login(self.user)

    # ── fixtures ──────────────────────────────────────────────────────────────
    def _stream(self, name='S', work_branch=None):
        body = {'name': name}
        if work_branch:
            body['work_branch'] = work_branch
        r = self.client.post(
            f'/api/devtools/streams/?project_id={self.project.id}',
            data=body,
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def _ran_once(self, stream_id, status=Run.Status.DONE):
        """Give the stream a past. `_stream_is_empty` asks whether a Run has ever executed
        for it, which is the cloud's way of asking whether varic has created the ref."""
        return Run.objects.create(
            owner=self.user,
            project=self.project,
            session=RunSession.objects.get(id=stream_id),
            status=status,
        )

    def _own(self, stream_id, user_owned=True):
        return self.client.post(
            f'/api/devtools/streams/{stream_id}/branch-ownership/?project_id={self.project.id}',
            data={'user_owned': user_owned},
            content_type='application/json',
        )

    def _queued_ticket(self, stream_id, tid):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=RunSession.objects.get(id=stream_id),
        )

    def _runner_get(self, path):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    # ── the hand-over itself ──────────────────────────────────────────────────
    def test_adopting_a_minted_branch_keeps_the_name_and_stamps_the_hand_over(self):
        """R224: adoption changes who owns the ref, never what it is called. A rename here
        would orphan the pushed branch and hand the next run someone else's pull request."""
        s = self._stream()
        self._ran_once(s['id'])
        r = self._own(s['id'])
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()
        self.assertEqual(out['base_branch'], s['base_branch'])
        self.assertTrue(out['user_owned_branch'])
        self.assertTrue(out['branch_adopted_at'])

    def test_an_adopted_lane_is_withheld_from_a_runner_without_the_capability(self):
        """THE test. The capability gate must be evaluated at CLAIM time, not only at
        creation, or a stream that flips mid-life is still handed to a runner that would
        `git worktree add -B` its branch and orphan the user's commits."""
        s = self._stream()
        self._ran_once(s['id'])
        self.assertEqual(self._own(s['id']).status_code, 200)
        self._queued_ticket(s['id'], 'AD-1')
        self.assertEqual(self._runner_get('/api/devtools/runner/next-job-v2/').status_code, 204)
        r = self._runner_get('/api/devtools/runner/next-job-v2/?caps=user-branch')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['base_branch_is_user_owned'])
        self.assertEqual(r.json()['base_branch'], s['base_branch'])

    def test_an_adopted_merge_op_is_withheld_from_a_runner_without_the_capability(self):
        """Merge-ops carry the destructive git — rebase, and moving a ref — so a mid-life
        flip has to reach that claim too, not just the coding one."""
        s = self._stream()
        self._ran_once(s['id'])
        self.assertEqual(self._own(s['id']).status_code, 200)
        RunSession.objects.filter(id=s['id']).update(merge_state=RunSession.MergeState.SYNCING)
        self.assertEqual(self._runner_get('/api/devtools/runner/next-merge-op/').status_code, 204)
        r = self._runner_get('/api/devtools/runner/next-merge-op/?caps=user-branch')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['base_branch_is_user_owned'])

    def test_an_adopted_branch_can_be_handed_back(self):
        """Reversible for a ref varic minted, so a mis-click is not a one-way door whose only
        escape is discarding the stream — its chat and ticket history with it."""
        s = self._stream()
        self._ran_once(s['id'])
        self._own(s['id'])
        r = self._own(s['id'], user_owned=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()['user_owned_branch'])
        self.assertIsNone(r.json()['branch_adopted_at'])
        self._queued_ticket(s['id'], 'AD-2')
        c = self._runner_get('/api/devtools/runner/next-job-v2/')
        self.assertEqual(c.status_code, 200, c.content)
        self.assertFalse(c.json()['base_branch_is_user_owned'])

    def test_a_branch_the_user_nominated_cannot_be_handed_to_varic(self):
        """The asymmetry `branch_adopted_at` exists to record. Release means varic resumes
        `worktree add -B`; on a ref varic never created that is force-moving someone's
        branch, and no button should be able to ask for it."""
        s = self._stream(name='Mine', work_branch='feat/mine')
        self._ran_once(s['id'])
        r = self._own(s['id'], user_owned=False)
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn('varic never created it', r.json()['detail'])

    # ── when it is refused ────────────────────────────────────────────────────
    def test_adoption_is_refused_while_a_run_is_in_flight(self):
        """The flag is read ONCE, at claim, and travels to the runner, which holds it for the
        whole cell. Flipping the row under a live run reaches nothing — that run keeps doing
        the exact `-B`-and-rebase the flag exists to prevent."""
        s = self._stream()
        self._ran_once(s['id'], status=Run.Status.RUNNING)
        r = self._own(s['id'])
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn('A run is in flight', r.json()['detail'])

    def test_adoption_is_refused_while_the_stream_is_shipping(self):
        s = self._stream()
        self._ran_once(s['id'])
        RunSession.objects.filter(id=s['id']).update(merge_state=RunSession.MergeState.SHIPPING)
        r = self._own(s['id'])
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn('syncing or shipping', r.json()['detail'])

    def test_adoption_is_refused_before_varic_has_ever_run(self):
        """varic mints the NAME at creation and the REF only when a run pushes, so there is
        nothing to take over yet — and the refusal names the door that does work."""
        s = self._stream()
        r = self._own(s['id'])
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn(s['base_branch'], r.json()['detail'])
        self.assertIn('create the workstream with it', r.json()['detail'])

    def test_a_closed_stream_cannot_change_hands(self):
        s = self._stream()
        self._ran_once(s['id'])
        RunSession.objects.filter(id=s['id']).update(status=RunSession.Status.CLOSED)
        r = self._own(s['id'])
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn('closed', r.json()['detail'])

    def test_setting_the_ownership_it_already_has_is_a_no_op(self):
        """Idempotent even mid-run: a client re-sending its own state must not be told a run
        is in flight, and must not restamp the adoption."""
        s = self._stream()
        self._ran_once(s['id'], status=Run.Status.RUNNING)
        r = self._own(s['id'], user_owned=False)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()['user_owned_branch'])
        self.assertIsNone(r.json()['branch_adopted_at'])

    def test_unknown_stream_is_a_404(self):
        self.assertEqual(self._own(9999).status_code, 404)

    # ── the interaction with the work-branch collision refusal ────────────────
    def test_adopting_does_not_free_the_name_for_another_stream(self):
        """`_normalize_work_branch` refuses "a branch varic already minted for this project",
        and adoption must not quietly change that answer. Two user-owned streams would not
        `-B` each other's commits away, but delivery still dedupes pull requests by BARE
        BRANCH NAME — the second stream would push its work into the first's PR."""
        s = self._stream()
        self._ran_once(s['id'])
        self.assertEqual(self._own(s['id']).status_code, 200)
        r = self.client.post(
            f'/api/devtools/streams/?project_id={self.project.id}',
            data={'name': 'Copycat', 'work_branch': s['base_branch']},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn('already minted', r.json()['detail'])

    def test_releasing_leaves_the_name_refused_too(self):
        """A released branch is plain varic-owned again, so the pre-Phase-4 half of the lookup
        covers it — this pins that clearing the stamp does not open the hole it closed."""
        s = self._stream()
        self._ran_once(s['id'])
        self._own(s['id'])
        self._own(s['id'], user_owned=False)
        r = self.client.post(
            f'/api/devtools/streams/?project_id={self.project.id}',
            data={'name': 'Copycat', 'work_branch': s['base_branch']},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 422, r.content)
