from django.contrib.auth.models import User
from django.test import TestCase, tag

from ..factories import mkproject
from ..harness.no_chat import without_chat
from ..models import DevToolsTicket, RunnerToken, RunSession


@tag('desktop')
class StreamTargetBranchTest(TestCase):
    """A workstream's target and work branch at creation, and which runner may claim its
    lane."""

    def setUp(self):

        self.user = User.objects.create_superuser('fb3_user', 'fb3@test.com', 'pw')
        # default_branch 'main'
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.RunSession = RunSession
        self.client.force_login(self.user)
        without_chat(self)

    def _post(self, path, data):
        return self.client.post(
            f'{path}?project_id={self.project.id}', data=data, content_type='application/json'
        )

    def _runner_get(self, path):
        return self.client.get(path, HTTP_AUTHORIZATION=f'Bearer {self.token}')

    def _runner_post(self, path, data):
        return self.client.post(
            path,
            data=data,
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def _stream(self, name, target=''):
        return self.RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            auto_close=False,
            status=self.RunSession.Status.ACTIVE,
            base_branch=f'runner/stream-{name}',
            target_branch=target,
        )

    # ── FB-27/FB-30: a stream on a branch the user already owns ──────────────────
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

    def test_an_unsluggable_stream_name_keeps_the_legacy_minted_name(self):
        """Emoji/blank/non-latin names slug to '' — those streams keep byte-for-byte the
        name they got before readable naming, so an untitled session is a zero diff."""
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
        """REPLACES `test_work_branch_in_the_runner_namespace_is_refused` (FB-5 Phase 3 D4).

        The old test asserted that any `runner/`-prefixed name was refused. That rule cannot
        survive `branch_template`: once a project can mint into `ENG/`, a prefix test refuses
        names varic has VACATED and waves through names varic is about to take — it stops
        answering the question it was asked. This is the check it was always approximating,
        and the collision it catches is a data-loss one rather than a namespace one:
        `git worktree add -B` force-moves the ref, so two sessions on one name rewinds one
        session's commits away on a throwaway clone with no reachable reflog, and
        `gh pr view <branch>` then hands the second session the first's pull request.
        """
        taken = self._post('/api/devtools/streams/', {'name': 'Checkout redesign'}).json()
        r = self._post('/api/devtools/streams/', {'name': 'E', 'work_branch': taken['base_branch']})
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn(taken['base_branch'], r.json()['detail'])

    def test_a_free_runner_prefixed_branch_is_no_longer_refused(self):
        """The other half of D4: the guard kept a USER from claiming
        varic's namespace, and a template is varic vacating it. A name nothing has minted is
        the user's to pick, whatever it starts with."""
        r = self._post(
            '/api/devtools/streams/', {'name': 'E', 'work_branch': 'runner/mine-by-hand'}
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['base_branch'], 'runner/mine-by-hand')
        self.assertTrue(r.json()['user_owned_branch'])

    def test_a_work_branch_git_would_reject_is_refused(self):
        """D4 also closed three git rules this path always missed — each of them used to pass
        here and then kill the run at `git worktree add`, after the claim, with nobody
        watching and the model already paid for."""
        for bad in ('has space', 'feat.lock', 'trailing.', '-leading', 'a//b'):
            with self.subTest(branch=bad):
                r = self._post('/api/devtools/streams/', {'name': 'E', 'work_branch': bad})
                self.assertEqual(r.status_code, 422, r.content)

    def _attached_stream(self, name='att', work='feat/mine'):
        return self.RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            auto_close=False,
            status=self.RunSession.Status.ACTIVE,
            base_branch=work,
            target_branch='',
            user_owned_branch=True,
        )

    def test_claim_withholds_a_user_owned_lane_without_the_capability(self):
        """The safety mechanism. A runner that doesn't advertise `user-branch` would run
        `git worktree add -B <the user's branch>` and rewind it, so it gets 204 instead."""
        stream = self._attached_stream()
        DevToolsTicket.objects.create(
            id='UB-1',
            agent='',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )
        r = self._runner_get('/api/devtools/runner/next-job-v2/')
        self.assertEqual(r.status_code, 204, r.content)
        r = self._runner_get('/api/devtools/runner/next-job-v2/?caps=user-branch')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['base_branch_is_user_owned'])
        self.assertEqual(r.json()['base_branch'], 'feat/mine')

    def test_a_varic_owned_lane_still_claims_without_the_capability(self):
        """Withholding must be scoped: an old runner keeps serving everything else."""
        stream = self._stream('normal')
        DevToolsTicket.objects.create(
            id='UB-2',
            agent='',
            type='feature',
            status='queued',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )
        r = self._runner_get('/api/devtools/runner/next-job-v2/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()['base_branch_is_user_owned'])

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
