"""ReasoningBank — the two GROUNDED confidence signals at the helper layer.

Negative: a lesson that was SURFACED to a run (its id in recalled_ids) whose mistake
recurred anyway is decayed, and retires once it falls below RETIRE_FLOOR. Positive:
a lesson recalled into a CLEAN run gets helped_count +1 and confidence +CONFIDENCE_HELPED.
Both are project-scoped, ACTIVE-only and fail-soft; everything else is a silent no-op so
a capture batch can never be rejected by them. The end-to-end half, through the endpoint,
is test_lessons_grounding.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..harness.lessons import _mk_lesson
from ..lessons import compute_content_hash, credit_helped, recall_lessons, upsert_lesson
from ..models import Project, ProjectLesson


# ──────────────────── decay / retire safeguard (slice 2) ─────────────────────
class DecayRetireSafeguardTest(TestCase):
    """The whole point of slice 2: a lesson that was SURFACED to a run (its id ∈
    recalled_ids) and whose mistake recurred ANYWAY is a negative signal — it gets
    decayed, and once it falls below RETIRE_FLOOR it retires and stops surfacing.
    A re-occurrence the run never saw (id ∉ recalled_ids) is left FLAT (slice 3 retired
    the reinforce-on-repeat path — repetition is not evidence of correctness)."""

    def setUp(self):
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.project = Project.objects.create(name='P', owner=self.user)

    # upsert_lesson() always CREATES at the model-default confidence (0.5) — it has no
    # confidence kwarg. To exercise decay/retire from an arbitrary starting confidence we
    # seed the row directly (with the matching content_hash) and then drive the dedup path
    # through upsert_lesson(), which is what the endpoint does.
    _SEED = dict(agent='bughunter', kind='avoid', title='Do not foo', tags=['x'])

    def _seed(self, **kw):
        meta = dict(self._SEED)
        meta.update({k: kw[k] for k in ('agent', 'kind', 'title', 'tags') if k in kw})
        ch = compute_content_hash(meta['agent'], meta['kind'], meta['title'], meta['tags'])
        defaults = dict(
            agent=meta['agent'],
            kind=meta['kind'],
            title=meta['title'],
            body='short',
            tags=meta['tags'],
            path_globs=['a.py'],
            outcome=ProjectLesson.Outcome.FAILURE,
            confidence=0.5,
            status=ProjectLesson.LessonStatus.ACTIVE,
            content_hash=ch,
        )
        defaults.update(
            {k: v for k, v in kw.items() if k not in ('agent', 'kind', 'title', 'tags')}
        )
        return ProjectLesson.objects.create(project=self.project, **defaults)

    def _dedup(self, recalled_ids=(), **kw):
        """Re-submit the seed's content via upsert_lesson to trigger the dedup branch."""
        meta = dict(self._SEED)
        meta.update(kw)
        return upsert_lesson(
            self.project,
            agent=meta['agent'],
            kind=meta['kind'],
            title=meta['title'],
            body=kw.get('body', 'short'),
            tags=meta['tags'],
            path_globs=['a.py'],
            outcome='failure',
            recalled_ids=recalled_ids,
        )

    def test_recalled_recurrence_decays_and_stamps(self):
        l = self._seed(confidence=0.5)
        self.assertEqual(l.miss_count, 0)
        self.assertIsNone(l.last_recurred_at)
        same = self._dedup(recalled_ids=(l.id,))
        self.assertEqual(same.id, l.id)
        l.refresh_from_db()
        self.assertAlmostEqual(l.confidence, 0.3, places=6)  # 0.5 − 0.2
        self.assertEqual(l.miss_count, 1)
        self.assertIsNotNone(l.last_recurred_at)
        self.assertEqual(l.status, ProjectLesson.LessonStatus.ACTIVE)  # 0.3 ≥ 0.15

    def test_two_strikes_retire_and_stop_surfacing(self):
        l = self._seed(confidence=0.5)
        self._dedup(recalled_ids=(l.id,))  # 0.5 → 0.3, miss=1
        l.refresh_from_db()
        self.assertEqual(l.status, ProjectLesson.LessonStatus.ACTIVE)
        # Second strike: 0.3 → 0.1 < 0.15 → RETIRED.
        self._dedup(recalled_ids=(l.id,))
        l.refresh_from_db()
        self.assertAlmostEqual(l.confidence, 0.1, places=6)
        self.assertEqual(l.miss_count, 2)
        self.assertEqual(l.status, ProjectLesson.LessonStatus.RETIRED)
        # A retired lesson NO LONGER appears in recall (ACTIVE-only filter).
        self.assertNotIn('Do not foo', [x.title for x in recall_lessons(self.project)])

    def test_confidence_floors_at_zero_never_negative(self):
        l = self._seed(confidence=0.05)  # below decay step
        # 0.05 → max(0, −0.15) = 0.0 < 0.15 → retired, never negative.
        self._dedup(recalled_ids=(l.id,))
        l.refresh_from_db()
        self.assertGreaterEqual(l.confidence, 0.0)
        self.assertAlmostEqual(l.confidence, 0.0, places=6)
        self.assertEqual(l.status, ProjectLesson.LessonStatus.RETIRED)

    def test_retired_lesson_no_longer_dedups_so_decay_cannot_recur(self):
        # After retire, the same content_hash creates a FRESH active row (upsert filters
        # ACTIVE) — so a retired lesson can't keep being decayed into oblivion.
        l = self._seed(confidence=0.2)
        self._dedup(recalled_ids=(l.id,))  # 0.2 → 0.0 → RETIRED
        l.refresh_from_db()
        self.assertEqual(l.status, ProjectLesson.LessonStatus.RETIRED)
        fresh = self._dedup(recalled_ids=(l.id,))  # l is RETIRED → new ACTIVE row
        self.assertNotEqual(fresh.id, l.id)
        self.assertEqual(fresh.status, ProjectLesson.LessonStatus.ACTIVE)
        self.assertAlmostEqual(fresh.confidence, 0.5)  # brand-new default, not decayed

    # ── the reinforce-vs-decay fork branches on recalled-membership ONLY ──
    def test_not_recalled_keeps_flat_no_miss_no_retire(self):
        # Verifier-grounded: a re-occurrence the run never recalled is NOT evidence of
        # correctness — confidence stays flat (the +0.1 reinforce path is retired). No
        # miss, no recurred stamp, no retire.
        l = self._seed(confidence=0.2)
        self._dedup(recalled_ids=())  # not recalled → flat
        l.refresh_from_db()
        self.assertAlmostEqual(l.confidence, 0.2, places=6)  # flat, NOT 0.3
        self.assertEqual(l.miss_count, 0)
        self.assertIsNone(l.last_recurred_at)
        self.assertEqual(l.status, ProjectLesson.LessonStatus.ACTIVE)

    def test_fork_branches_on_recalled_membership_only(self):
        # Two identical-but-for-title lessons, same confidence. The ONLY difference is
        # whether the dedup-target's id is in recalled_ids. The recalled side DECAYS; the
        # non-recalled side stays FLAT (repetition no longer reinforces) — proving the
        # fork keys on membership, not on any property of the lesson.
        a = self._seed(title='A', confidence=0.4)
        b = self._seed(title='B', confidence=0.4)
        self._dedup(title='A', recalled_ids=(a.id,))  # dedups to A, a.id recalled → decay
        self._dedup(title='B', recalled_ids=(a.id,))  # dedups to B, a.id ≠ b.id → flat
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertAlmostEqual(a.confidence, 0.2, places=6)  # 0.4 − 0.2
        self.assertAlmostEqual(b.confidence, 0.4, places=6)  # flat, NOT 0.5
        self.assertEqual(a.miss_count, 1)
        self.assertEqual(b.miss_count, 0)

    def test_unrelated_recalled_ids_do_not_decay(self):
        # recalled_ids containing some OTHER lesson's id must not touch this one: it falls
        # to the non-recalled branch, which is now FLAT (no reinforce), and no decay/miss.
        l = self._seed(confidence=0.5)
        self._dedup(recalled_ids=(999999,))  # id not this lesson → flat (no decay)
        l.refresh_from_db()
        self.assertAlmostEqual(l.confidence, 0.5, places=6)  # flat, NOT 0.6
        self.assertEqual(l.miss_count, 0)

    def test_decay_works_with_set_and_list_recalled_ids(self):
        # The endpoint passes a set; direct callers may pass a list/tuple. Both must work.
        for i, rid_factory in enumerate((lambda x: {x}, lambda x: [x], lambda x: (x,))):
            title = f'rid{i}'
            l = self._seed(title=title, confidence=0.5)
            self._dedup(title=title, recalled_ids=rid_factory(l.id))
            l.refresh_from_db()
            self.assertAlmostEqual(l.confidence, 0.3, places=6)


# ───────────────── credit_helped (slice 3: grounded positive) ─────────────────
class CreditHelpedTest(TestCase):
    """The NEW grounded positive signal: a lesson recalled into a CLEAN run gets
    helped_count +1 and confidence +CONFIDENCE_HELPED (capped at 1.0). It only touches
    ACTIVE rows of the SAME project whose id is in recalled_ids; everything else is a
    silent no-op (fail-soft) so it can never reject a capture batch."""

    def setUp(self):
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.project = Project.objects.create(name='P', owner=self.user)
        self.other = Project.objects.create(name='Q', owner=self.user)

    def test_recalled_ids_bump_helped_and_confidence(self):
        a = _mk_lesson(self.project, title='a', confidence=0.5)
        b = _mk_lesson(self.project, title='b', confidence=0.7)
        credit_helped(self.project, [a.id, b.id])
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(a.helped_count, 1)
        self.assertEqual(b.helped_count, 1)
        self.assertAlmostEqual(a.confidence, 0.6, places=6)  # 0.5 + 0.1
        self.assertAlmostEqual(b.confidence, 0.8, places=6)  # 0.7 + 0.1

    def test_confidence_capped_at_one(self):
        l = _mk_lesson(self.project, title='hi', confidence=0.95)
        credit_helped(self.project, [l.id])  # 0.95 + 0.1 → cap 1.0
        l.refresh_from_db()
        self.assertEqual(l.helped_count, 1)
        self.assertAlmostEqual(l.confidence, 1.0, places=6)
        # Already at 1.0 — another credit still counts the help but can't exceed the cap.
        credit_helped(self.project, [l.id])
        l.refresh_from_db()
        self.assertEqual(l.helped_count, 2)
        self.assertAlmostEqual(l.confidence, 1.0, places=6)

    def test_empty_recalled_ids_is_noop(self):
        l = _mk_lesson(self.project, title='x', confidence=0.5)
        credit_helped(self.project, [])  # empty → no-op, no raise
        credit_helped(self.project, None)  # None → no-op, no raise
        l.refresh_from_db()
        self.assertEqual(l.helped_count, 0)
        self.assertAlmostEqual(l.confidence, 0.5, places=6)

    def test_ignores_retired_and_superseded(self):
        retired = _mk_lesson(
            self.project, title='r', confidence=0.5, status=ProjectLesson.LessonStatus.RETIRED
        )
        superseded = _mk_lesson(
            self.project, title='s', confidence=0.5, status=ProjectLesson.LessonStatus.SUPERSEDED
        )
        credit_helped(self.project, [retired.id, superseded.id])
        retired.refresh_from_db()
        superseded.refresh_from_db()
        # Non-ACTIVE rows are filtered out — no help, no confidence change.
        self.assertEqual(retired.helped_count, 0)
        self.assertEqual(superseded.helped_count, 0)
        self.assertAlmostEqual(retired.confidence, 0.5, places=6)
        self.assertAlmostEqual(superseded.confidence, 0.5, places=6)

    def test_ignores_wrong_project(self):
        mine = _mk_lesson(self.project, title='mine', confidence=0.5)
        theirs = _mk_lesson(self.other, title='theirs', confidence=0.5)
        # Crediting MY project with THEIR lesson id must not touch theirs (project-scoped).
        credit_helped(self.project, [mine.id, theirs.id])
        mine.refresh_from_db()
        theirs.refresh_from_db()
        self.assertEqual(mine.helped_count, 1)
        self.assertEqual(theirs.helped_count, 0)
        self.assertAlmostEqual(theirs.confidence, 0.5, places=6)

    def test_ignores_nonexistent_ids(self):
        l = _mk_lesson(self.project, title='real', confidence=0.5)
        credit_helped(self.project, [l.id, 999999, 1234567])  # ghosts ignored
        l.refresh_from_db()
        self.assertEqual(l.helped_count, 1)
        self.assertAlmostEqual(l.confidence, 0.6, places=6)

    def test_no_credit_double_count_within_one_call(self):
        # Adversarial: a duplicated id in recalled_ids must credit the lesson ONCE per
        # call, not twice. (set() upstream dedups, but credit_helped accepts any iterable;
        # the id__in query returns one row regardless of input multiplicity.)
        l = _mk_lesson(self.project, title='dup', confidence=0.5)
        credit_helped(self.project, [l.id, l.id, l.id])
        l.refresh_from_db()
        self.assertEqual(l.helped_count, 1)  # NOT 3
        self.assertAlmostEqual(l.confidence, 0.6, places=6)  # NOT 0.8

    def test_huge_recalled_ids_is_harmless(self):
        # Adversarial: a forged/huge recalled_ids that matches nothing in the project is a
        # silent no-op — no over-credit, no crash.
        l = _mk_lesson(self.project, title='real', confidence=0.5)
        credit_helped(self.project, list(range(900000, 905000)))  # 5k ghost ids
        l.refresh_from_db()
        self.assertEqual(l.helped_count, 0)
        self.assertAlmostEqual(l.confidence, 0.5, places=6)
