from django.contrib.auth.models import User
from django.test import TestCase, tag

from ..factories import mkproject
from ..models import (
    DevToolsConversation,
    DevToolsTicket,
    RunnerToken,
    RunSession,
)


@tag('desktop')
class StreamTargetBranchTest(TestCase):
    """FB-3: per-stream target branch (cloud/backend side). Covers the API surface the local
    orchestrator suite can't: the runner-token merge-op chokepoint, the SHIPPED_TO_BRANCH
    terminal state + per-target-branch behind coordination, and the local-only ship gate.

    NOTE: backend tests need the Postgres test DB (`manage.py test devtools`) — they are not run
    in the offline worktree. The equivalent LOCAL path is verified in
    services/orchestrator/tests/test_streams_target_branch.py (per-target / shipped_to_branch)
    and test_streams_merge_ops.py (the chokepoint + the ship gate).
    """

    def setUp(self):

        self.user = User.objects.create_superuser('fb3_user', 'fb3@test.com', 'pw')
        # default execution_mode is 'cloud'; default_branch 'main'
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.RunSession = RunSession
        self.client.force_login(self.user)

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

    def _stream(self, name, target='', merge_state=None):
        return self.RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            auto_close=False,
            status=self.RunSession.Status.ACTIVE,
            merge_state=merge_state or self.RunSession.MergeState.IDLE,
            base_branch=f'runner/stream-{name}',
            target_branch=target,
        )

    def _done_ticket(self, tid, stream):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status='done',
            prerequisites=[],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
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
        """Same ref on both sides makes /changes/ return an honest-looking 'empty' (R120)."""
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

    def test_promote_offers_the_same_choice(self):
        # Stream-scoped source: General chat creates nothing (GENERAL_CHAT_SPLIT_PLAN §2), so
        # only a conversation that already belongs to a stream can be forked. The branch choice
        # this case is about is unchanged by where the source sits.
        conv = DevToolsConversation.objects.create(
            owner=self.user,
            project=self.project,
            model='claude-haiku-4-5-20251001',
            title='t',
            stream=self._stream('source'),
        )
        r = self._post(
            f'/api/devtools/conversations/{conv.id}/promote/',
            {'name': 'P', 'work_branch': 'feat/mine'},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['stream']['base_branch'], 'feat/mine')
        self.assertTrue(r.json()['stream']['user_owned_branch'])

    def _attached_stream(self, name='att', work='feat/mine', merge_state=None):
        return self.RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name=name,
            auto_close=False,
            status=self.RunSession.Status.ACTIVE,
            merge_state=merge_state or self.RunSession.MergeState.IDLE,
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

    def test_merge_op_withholds_a_user_owned_stream_without_the_capability(self):
        """Merge-ops carry the destructive git (rebase / moving a ref), so the same rule."""
        self._attached_stream(merge_state=self.RunSession.MergeState.SYNCING)
        r = self._runner_get('/api/devtools/runner/next-merge-op/')
        self.assertEqual(r.status_code, 204, r.content)
        r = self._runner_get('/api/devtools/runner/next-merge-op/?caps=user-branch')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['base_branch_is_user_owned'])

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

    def test_ship_is_not_blocked_by_being_behind(self):
        """A PR against a target that has moved on is normal. The behind-gate exists for the
        ff-ship shape only; enforcing it here would put a merge commit on the user's branch
        purely to satisfy a rule that no longer applies to how this stream delivers."""
        stream = self._attached_stream()
        stream.behind_count = 3
        stream.save(update_fields=['behind_count'])
        self._done_ticket('UB-3', stream)
        r = self._post(f'/api/devtools/streams/{stream.id}/ship/', {})
        self.assertEqual(r.status_code, 200, r.content)
        stream.refresh_from_db()
        self.assertEqual(stream.merge_state, self.RunSession.MergeState.SHIPPING)

    def test_a_behind_varic_owned_stream_is_still_blocked(self):
        stream = self._stream('normal2')
        stream.behind_count = 3
        stream.save(update_fields=['behind_count'])
        self._done_ticket('UB-4', stream)
        r = self._post(f'/api/devtools/streams/{stream.id}/ship/', {})
        self.assertEqual(r.status_code, 409, r.content)

    def test_pr_ship_never_reads_as_landed_in_the_target(self):
        """A PR is not a landing. Even when the target IS the default branch, the terminal state
        must be SHIPPED_TO_BRANCH, and the note (the only place the PR URL appears) is kept."""
        stream = self._attached_stream(merge_state=self.RunSession.MergeState.SHIPPING)
        r = self._runner_post(
            '/api/devtools/runner/merge-op-result/',
            {
                'stream_id': stream.id,
                'op': 'ship',
                'outcome': 'shipped',
                'note': 'Pull request opened into main: https://gh/pr/1',
            },
        )
        self.assertEqual(r.status_code, 200, r.content)
        stream.refresh_from_db()
        self.assertEqual(stream.merge_state, self.RunSession.MergeState.SHIPPED_TO_BRANCH)
        self.assertIn('https://gh/pr/1', stream.merge_note)

    def test_a_failed_pr_ship_says_why_in_the_room(self):
        stream = self._attached_stream(merge_state=self.RunSession.MergeState.SHIPPING)
        r = self._runner_post(
            '/api/devtools/runner/merge-op-result/',
            {
                'stream_id': stream.id,
                'op': 'ship',
                'outcome': 'failed',
                'note': 'no GitHub credentials — cannot open a pull request for this branch',
            },
        )
        self.assertEqual(r.status_code, 200, r.content)
        stream.refresh_from_db()
        self.assertEqual(stream.merge_state, self.RunSession.MergeState.IDLE)
        self.assertIn('no GitHub credentials', stream.merge_note)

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

    # ── chokepoint: next_merge_op sends the target as default_branch ─────────────
    def test_next_merge_op_sends_target_branch(self):
        s = self._stream('A', target='epic/x', merge_state=self.RunSession.MergeState.SHIPPING)
        op = self._runner_get('/api/devtools/runner/next-merge-op/').json()
        self.assertEqual(op['op'], 'ship')
        self.assertEqual(op['default_branch'], 'epic/x')
        self.assertEqual(op['base_branch'], s.base_branch)

    def test_next_merge_op_default_target_uses_project_default(self):
        self._stream('A', target='', merge_state=self.RunSession.MergeState.SHIPPING)
        op = self._runner_get('/api/devtools/runner/next-merge-op/').json()
        self.assertEqual(op['default_branch'], 'main')

    # ── shipped_to_branch terminal state + per-target coordination ───────────────
    def test_shipped_to_branch_and_per_target_coordination(self):
        a = self._stream('A', target='epic/x', merge_state=self.RunSession.MergeState.SHIPPING)
        b = self._stream('B', target='epic/x')  # same target X
        c = self._stream('C', target='')  # default target
        r = self._runner_post(
            '/api/devtools/runner/merge-op-result/',
            {'stream_id': a.id, 'op': 'ship', 'outcome': 'shipped', 'last_main_sha': 'sha1'},
        )
        self.assertEqual(r.status_code, 200, r.content)
        a.refresh_from_db()
        b.refresh_from_db()
        c.refresh_from_db()
        self.assertEqual(a.merge_state, self.RunSession.MergeState.SHIPPED_TO_BRANCH)  # not SHIPPED
        self.assertEqual(a.status, self.RunSession.Status.CLOSED)
        self.assertEqual(b.behind_count, 1)  # same target X → behind
        self.assertEqual(c.behind_count, 0)  # default target → untouched
        # and the shipped_to_branch stream is still listed (doesn't vanish)
        ids = {
            x['id']
            for x in self.client.get(f'/api/devtools/streams/?project_id={self.project.id}').json()
        }
        self.assertIn(a.id, ids)

    def test_a_shipped_result_delivered_twice_counts_once(self):
        # The runner retries the POST until it is confirmed; the first may have landed.
        a = self._stream('A', target='', merge_state=self.RunSession.MergeState.SHIPPING)
        b = self._stream('B', target='')
        body = {'stream_id': a.id, 'op': 'ship', 'outcome': 'shipped', 'last_main_sha': 'sha1'}
        first = self._runner_post('/api/devtools/runner/merge-op-result/', body)
        a.refresh_from_db()
        closed_at = a.closed_at
        again = self._runner_post('/api/devtools/runner/merge-op-result/', body)
        self.assertEqual((first.status_code, again.status_code), (200, 200))
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(b.behind_count, 1)
        self.assertEqual((a.merge_state, a.closed_at), ('shipped', closed_at))

    def test_default_ship_does_not_bump_branch_target_sibling(self):
        a = self._stream('A', target='', merge_state=self.RunSession.MergeState.SHIPPING)
        x = self._stream('X', target='epic/x')  # different (branch) target
        self._runner_post(
            '/api/devtools/runner/merge-op-result/',
            {'stream_id': a.id, 'op': 'ship', 'outcome': 'shipped', 'last_main_sha': 'sha1'},
        )
        a.refresh_from_db()
        x.refresh_from_db()
        self.assertEqual(
            a.merge_state, self.RunSession.MergeState.SHIPPED
        )  # default → plain shipped
        self.assertEqual(x.behind_count, 0)  # branch-target sibling untouched

    # ── cloud + local non-default ship both allowed (cloud pushes origin/X in the runner) ────
    def test_cloud_ship_of_branch_target_allowed(self):
        # Cloud ship into a non-default branch is now supported: the runner ff-pushes the shipped
        # ref to origin/X. The gate that used to 409 here is removed; only merge_state moves.
        s = self._stream('A', target='epic/x')
        self._done_ticket('fb3-c1', s)
        r = self._post(f'/api/devtools/streams/{s.id}/ship/', {})
        self.assertEqual(r.status_code, 200, r.content)
        s.refresh_from_db()
        self.assertEqual(s.merge_state, self.RunSession.MergeState.SHIPPING)

    def test_local_ship_of_branch_target_allowed(self):
        from ..models import Project as _P

        self.project.execution_mode = _P.ExecutionMode.LOCAL
        self.project.save(update_fields=['execution_mode'])
        s = self._stream('A', target='epic/x')
        self._done_ticket('fb3-l1', s)
        r = self._post(f'/api/devtools/streams/{s.id}/ship/', {})
        self.assertEqual(r.status_code, 200, r.content)
        s.refresh_from_db()
        self.assertEqual(s.merge_state, self.RunSession.MergeState.SHIPPING)
