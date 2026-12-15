"""Two streams must never end up on ONE branch (cloud plane).

The AUTHORITATIVE half of the twin — `orchestrator/tests/test_streams_squatting.py` asserts
the same rules against the local orchestrator, and the backend wins when the two disagree.
The pure-function rules underneath both are `orchestrator/tests/test_branch_naming_collision.py`.

THE EXECUTED REPRO these pin, against the code before them:

    POST /streams/ {"name":"Squatter","work_branch":"runner/feat/rebrand-s2"} -> 200
    POST /streams/ {"name":"Rebrand"}                                         -> 200,
                                                            mints runner/feat/rebrand-s2

Two streams, one ref, no error anywhere. The second is varic-owned, so `attach.py` runs
`git worktree add -B` and force-moves the ref the first has been committing to — on a
throwaway cloud clone with no reflog the user can reach — and `delivery.py`/`mergecell.py`
then dedupe the pull request by BARE BRANCH NAME, landing the second's work in the first's
PR. Under the `runner/` prefix refusal that FB-5 Phase 3 D4 replaced, both calls were 422:
the prefix blocked the whole NAMESPACE, and the lookup that replaced it sees only rows that
already exist. The name is fully predictable — the template is a visible setting and `s<id>`
is sequential.

Backend tests need the Postgres test DB (`manage.py test devtools`); preflight runs this
module through `infra/scripts/backend_tests.sh`.
"""

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase

from .. import branch_naming
from ..factories import mkproject
from ..models import DevToolsConversation, RetiredBranch, RunSession


class BranchCollisionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('collide_user', 'collide@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)

    def _post(self, path, body):
        return self.client.post(
            f'{path}?project_id={self.project.id}', data=body, content_type='application/json'
        )

    def _stream(self, name='Rebrand', **extra):
        return self._post('/api/devtools/streams/', {'name': name, **extra})

    # ── FINDING 1a: the guard looks FORWARD ───────────────────────────────────
    def test_a_name_varic_is_about_to_mint_cannot_be_squatted(self):
        """The repro in this module's docstring, refused at step one."""
        r = self._stream('Squatter', work_branch='runner/feat/rebrand-s2')
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn('runner/feat/rebrand-s2', r.json()['detail'])
        self.assertIn('varic mints', r.json()['detail'])

    def test_the_whole_shape_of_the_default_template_is_varics(self):
        for branch in (
            'runner/feat/anything-s1',
            'runner/fix/anything-r99',
            'runner/feat/x-wf31-1',
        ):
            with self.subTest(branch=branch):
                self.assertEqual(self._stream('S', work_branch=branch).status_code, 422)

    def test_a_name_the_template_cannot_render_is_still_the_users(self):
        """The other half of D4: the guard must not go back to
        owning a namespace. `runner/mine-by-hand` is two segments where the template is
        three, and `runner/feat/my-own-thing` ends in no id token varic ever produces — so
        nothing varic mints can collide with either."""
        for branch in ('runner/mine-by-hand', 'runner/feat/my-own-thing', 'feat/my-branch'):
            with self.subTest(branch=branch):
                r = self._stream(branch, work_branch=branch)
                self.assertEqual(r.status_code, 200, r.content)
                self.assertEqual(r.json()['base_branch'], branch)

    def test_the_guard_follows_the_workspaces_template(self):
        """A prefix cannot do this, which is why D4 dropped one — the refusal has to move
        when the setting does, in both directions at once."""
        self.project.workspace.branch_template = 'ENG/{slug}-{id}'
        self.project.workspace.save(update_fields=['branch_template'])
        self.assertEqual(self._stream('A', work_branch='ENG/checkout-s58').status_code, 422)
        # …and the built-in stays guarded too: `mint_branch` falls back to DEFAULT_TEMPLATE
        # when the project's own render equals the stream's target.
        self.assertEqual(self._stream('B', work_branch='runner/feat/x-s1').status_code, 422)
        self.assertEqual(self._stream('C', work_branch='ENG/checkout').status_code, 200)

    def test_promote_from_chat_is_guarded_by_the_same_rule(self):
        """Two entry points that meant different things by the same words would be worse
        than neither — `promote` offers the same branch choice as the New-stream dialog."""
        # Stream-scoped source: General chat creates nothing (GENERAL_CHAT_SPLIT_PLAN §2). The
        # rule under test is the branch guard, which does not care which stream the source is in.
        source = RunSession.objects.create(
            owner=self.user, project=self.project, name='source', auto_close=False
        )
        conv = DevToolsConversation.objects.create(
            owner=self.user,
            project=self.project,
            model='claude-haiku-4-5-20251001',
            title='t',
            stream=source,
        )
        r = self._post(
            f'/api/devtools/conversations/{conv.id}/promote/',
            {'name': 'P', 'work_branch': 'runner/feat/promoted-s9'},
        )
        self.assertEqual(r.status_code, 422, r.content)

    # ── FINDING 1b: the MINT is collision-aware ──────────────────────────────
    def test_the_mint_re_mints_around_a_name_already_in_use(self):
        """The forward guard is a 422 shown to a human. Seven of the eight mint sites have
        no human, so "is this free" is asked again at the moment the name is STORED."""
        first = self._stream('Rebrand').json()
        predicted = branch_naming.mint_branch(
            'Rebrand', f's{first["id"] + 1}', f'runner/stream-{first["id"] + 1}'
        )
        RetiredBranch.objects.create(project=self.project, name=predicted)
        second = self._stream('Rebrand').json()
        self.assertEqual(second['base_branch'], f'{predicted}-2')
        self.assertNotEqual(second['base_branch'], first['base_branch'])

    def test_a_users_own_branch_also_blocks_a_mint(self):
        """WIDER than "did varic make this": two sessions on one ref is a collision whoever
        owns it, because the pull-request dedupe is by bare branch name."""
        squatter = RunSession.objects.create(
            owner=self.user, project=self.project, user_owned_branch=True, auto_close=True
        )
        # The next stream created takes the id after this row's, so its name is knowable.
        nxt = squatter.id + 1
        predicted = branch_naming.mint_branch('Rebrand', f's{nxt}', f'runner/stream-{nxt}')
        squatter.base_branch = predicted
        squatter.save(update_fields=['base_branch'])
        stream = self._stream('Rebrand').json()
        self.assertEqual(stream['id'], nxt)
        self.assertEqual(stream['base_branch'], f'{predicted}-2')

    # ── FINDING 1: the constraint that makes losing the race loud ────────────
    def test_two_sessions_cannot_share_one_minted_branch(self):
        RunSession.objects.create(
            owner=self.user, project=self.project, base_branch='runner/feat/x-s1'
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RunSession.objects.create(
                    owner=self.user, project=self.project, base_branch='runner/feat/x-s1'
                )

    def test_the_constraint_leaves_the_normal_states_alone(self):
        """Blank is the transient state EVERY session passes through (the mint needs the row
        id), and two streams on one USER-owned branch is a weaker, pre-existing hazard that
        `-B` is not part of."""
        RunSession.objects.create(owner=self.user, project=self.project)
        RunSession.objects.create(owner=self.user, project=self.project)
        RunSession.objects.create(
            owner=self.user, project=self.project, base_branch='mine', user_owned_branch=True
        )
        RunSession.objects.create(
            owner=self.user, project=self.project, base_branch='mine', user_owned_branch=True
        )
        self.assertEqual(RunSession.objects.filter(project=self.project).count(), 4)

    def test_another_project_may_hold_the_same_name(self):
        other = mkproject(name='Y', github_repo='o/y', owner=self.user)
        RunSession.objects.create(
            owner=self.user, project=self.project, base_branch='runner/feat/x-s1'
        )
        RunSession.objects.create(owner=self.user, project=other, base_branch='runner/feat/x-s1')

    # ── FINDING 2: a discarded stream's name stays refused ───────────────────
    def test_discarding_a_stream_does_not_free_its_branch(self):
        """`discard_stream` deletes the ROW; the git ref lives on — still on the remote,
        frequently with an open pull request. An unsluggable name is used on purpose: it
        falls back to `runner/stream-<id>`, which is three segments short of the template
        and therefore invisible to the forward guard. Only the tombstone catches it."""
        s = self._stream('🎉').json()
        self.assertEqual(s['base_branch'], f'runner/stream-{s["id"]}')
        r = self.client.delete(
            f'/api/devtools/streams/{s["id"]}/?project_id={self.project.id}',
        )
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(RunSession.objects.filter(id=s['id']).exists())
        again = self._stream('Copycat', work_branch=s['base_branch'])
        self.assertEqual(again.status_code, 422, again.content)
        self.assertIn('already minted', again.json()['detail'])

    def test_a_discarded_name_is_not_re_minted_either(self):
        s = self._stream('🎉').json()
        self.client.delete(f'/api/devtools/streams/{s["id"]}/?project_id={self.project.id}')
        self.assertEqual(
            RetiredBranch.objects.filter(project=self.project, name=s['base_branch']).count(), 1
        )

    def test_discarding_does_not_reserve_a_branch_the_user_owns(self):
        """A branch the USER nominated is theirs. Reserving it forever because they once
        pointed a discarded stream at it would be varic taking a namespace it was lent."""
        s = self._stream('Mine', work_branch='feat/mine').json()
        self.client.delete(f'/api/devtools/streams/{s["id"]}/?project_id={self.project.id}')
        self.assertFalse(RetiredBranch.objects.filter(project=self.project).exists())
        self.assertEqual(self._stream('Again', work_branch='feat/mine').status_code, 200)

    # ── FINDING 3: a placeholder nothing can see ─────────────────────────────
    def test_an_unseen_placeholder_is_refused_where_the_typist_is(self):
        """`{Ticket}` used to save fine and then render as the literal word `Ticket` into a
        real branch name — exactly what the `{tikcet}` refusal exists to prevent."""
        for tpl in ('runner/{Ticket}-{id}', 'runner/{ticket-id}-{id}', 'runner/{ slug }-{id}'):
            with self.subTest(template=tpl):
                r = self.client.put(
                    f'/api/devtools/workspaces/{self.project.workspace_id}/naming/',
                    data={'branch_template': tpl},
                    content_type='application/json',
                )
                self.assertEqual(r.status_code, 422, r.content)
