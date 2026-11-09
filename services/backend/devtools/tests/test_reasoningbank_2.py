from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from ..factories import mkproject
from ..models import ProjectLesson as _ProjectLesson


class ReasoningBankStatsTest(TestCase):
    """Memory-health aggregates for the ReasoningBank insights panel.

    Risk under test = the aggregation math (status-scoped counts/avg/by_kind/top vs.
    lifetime sums across ALL lessons incl. retired), the zero-signal division guard,
    project isolation, and owner-auth on the read-only stats endpoint.

    Seed = one project (A) with 12 ProjectLesson rows with KNOWN field values, plus a
    second project (B) to prove isolation. Every asserted value is hand-computed from
    the seed below — no value is read back out of the production code.
    """

    URL = '/api/devtools/projects/{}/reasoningbank/stats/'

    # ── helpers ───────────────────────────────────────────────────────────────
    def _lesson(
        self,
        project,
        *,
        kind,
        status,
        conf,
        hit,
        helped,
        miss,
        agent='',
        title=None,
        created_at=None,
    ):
        Status = _ProjectLesson.LessonStatus  # noqa: F841
        Kind = _ProjectLesson.Kind  # noqa: F841
        l = _ProjectLesson.objects.create(
            project=project,
            agent=agent,
            kind=kind,
            title=title or f'{kind}-{status}-h{hit}',
            body='b',
            tags=[],
            path_globs=[],
            outcome=_ProjectLesson.Outcome.FAILURE,
            confidence=conf,
            hit_count=hit,
            helped_count=helped,
            miss_count=miss,
            status=status,
        )
        if created_at is not None:
            # created_at is auto_now_add → must be forced post-create via .update().
            _ProjectLesson.objects.filter(pk=l.pk).update(created_at=created_at)
            l.refresh_from_db()
        return l

    def setUp(self):
        from datetime import timedelta

        Status = _ProjectLesson.LessonStatus
        Kind = _ProjectLesson.Kind
        self.now = timezone.now()

        self.user_a = User.objects.create_user('rbs_a', 'rbsa@test.com', 'pw')
        self.user_b = User.objects.create_user('rbs_b', 'rbsb@test.com', 'pw')
        self.project = mkproject(name='A', github_repo='o/a', owner=self.user_a)
        self.project_b = mkproject(name='B', github_repo='o/b', owner=self.user_b)

        # ── Project A seed (12 lessons) ───────────────────────────────────────
        # ACTIVE (9): avoid×4, prefer×3, fact×2.  Confidence chosen so the ACTIVE
        # mean is exact: confidences = [0.9,0.8,0.7,0.6, 0.5,0.4,0.3, 0.2,0.1]
        #   sum = 4.5 over 9 → avg_confidence = 0.5 EXACT.
        # hit/helped/miss are tracked separately for the lifetime-sum assertions.
        L = self._lesson
        p = self.project
        # ACTIVE — avoid (4)
        L(
            p,
            kind=Kind.AVOID,
            status=Status.ACTIVE,
            conf=0.9,
            hit=10,
            helped=6,
            miss=1,
            agent='bughunter',
            title='avoid-A-top',
        )
        L(
            p,
            kind=Kind.AVOID,
            status=Status.ACTIVE,
            conf=0.8,
            hit=8,
            helped=4,
            miss=0,
            agent='sherlock',
        )
        L(p, kind=Kind.AVOID, status=Status.ACTIVE, conf=0.7, hit=5, helped=2, miss=2)
        L(p, kind=Kind.AVOID, status=Status.ACTIVE, conf=0.6, hit=0, helped=0, miss=0)
        # ACTIVE — prefer (3)
        L(
            p,
            kind=Kind.PREFER,
            status=Status.ACTIVE,
            conf=0.5,
            hit=7,
            helped=3,
            miss=1,
            agent='codezilla',
        )
        L(p, kind=Kind.PREFER, status=Status.ACTIVE, conf=0.4, hit=3, helped=1, miss=0)
        L(p, kind=Kind.PREFER, status=Status.ACTIVE, conf=0.3, hit=1, helped=0, miss=0)
        # ACTIVE — fact (2)
        L(p, kind=Kind.FACT, status=Status.ACTIVE, conf=0.2, hit=2, helped=1, miss=0)
        L(p, kind=Kind.FACT, status=Status.ACTIVE, conf=0.1, hit=0, helped=0, miss=0)

        # RETIRED (2): excluded from counts/avg/by_kind/top but INCLUDED in sums.
        L(
            p,
            kind=Kind.AVOID,
            status=Status.RETIRED,
            conf=0.05,
            hit=20,
            helped=5,
            miss=9,
            title='retired-bignum',
        )
        L(p, kind=Kind.FACT, status=Status.RETIRED, conf=0.02, hit=4, helped=2, miss=1)
        # SUPERSEDED (1): also excluded from counts/avg/by_kind/top, INCLUDED in sums.
        L(p, kind=Kind.PREFER, status=Status.SUPERSEDED, conf=0.99, hit=3, helped=3, miss=0)

        # Hand-computed lifetime sums across ALL 12 rows:
        #   hit_total    = 10+8+5+0 +7+3+1 +2+0 +20+4 +3 = 63
        #   helped_total = 6+4+2+0 +3+1+0 +1+0 +5+2  +3 = 27
        #   miss_total   = 1+0+2+0 +1+0+0 +0+0 +9+1  +0 = 14
        self.HIT_TOTAL = 63
        self.HELPED_TOTAL = 27
        self.MISS_TOTAL = 14

        # ── created_at windows ────────────────────────────────────────────────
        # Re-stamp two ACTIVE avoid rows so the time windows are deterministic:
        #   one at 10 days ago  → in 30d, out of 7d
        #   one at 40 days ago  → out of both
        # (the rest keep their fresh auto_now_add ≈ self.now → all in both windows).
        avoid_active = _ProjectLesson.objects.filter(
            project=p, status=Status.ACTIVE, kind=Kind.AVOID
        ).order_by('hit_count')
        # hit=0 row → 40 days ago; hit=5 row → 10 days ago.
        old40 = avoid_active[0]  # hit=0
        old10 = avoid_active[1]  # hit=5
        _ProjectLesson.objects.filter(pk=old40.pk).update(created_at=self.now - timedelta(days=40))
        _ProjectLesson.objects.filter(pk=old10.pk).update(created_at=self.now - timedelta(days=10))
        # Total rows = 12. Fresh rows (≈now) = 12 − 2 = 10.
        #   created_last_7d  = 10  (only the 40d and 10d rows fall outside)
        #   created_last_30d = 11  (the 10d row is inside 30d; only the 40d row is outside)
        self.CREATED_7D = 10
        self.CREATED_30D = 11

        # ── Project B seed (isolation): different magnitudes so any leak shows ──
        L(
            self.project_b,
            kind=Kind.AVOID,
            status=Status.ACTIVE,
            conf=0.99,
            hit=999,
            helped=999,
            miss=999,
            title='B-leak-canary',
        )
        L(
            self.project_b,
            kind=Kind.FACT,
            status=Status.RETIRED,
            conf=0.5,
            hit=500,
            helped=0,
            miss=0,
        )

    # ── direct project_stats() unit assertions ────────────────────────────────
    def _stats(self, project):
        from ..lessons import project_stats

        return project_stats(project)

    def test_status_counts(self):
        s = self._stats(self.project)
        self.assertEqual(s['active'], 9)
        self.assertEqual(s['retired'], 2)  # SUPERSEDED is NOT counted as retired
        self.assertEqual(s['total'], 12)  # active + retired + superseded

    def test_avg_confidence_active_only(self):
        s = self._stats(self.project)
        # Mean of the 9 ACTIVE confidences only (retired 0.05/0.02, superseded 0.99 excluded).
        self.assertAlmostEqual(s['avg_confidence'], 0.5, places=9)

    def test_lifetime_sums_include_retired_and_superseded(self):
        s = self._stats(self.project)
        self.assertEqual(s['hit_total'], self.HIT_TOTAL)  # 63
        self.assertEqual(s['helped_total'], self.HELPED_TOTAL)  # 27
        self.assertEqual(s['miss_total'], self.MISS_TOTAL)  # 14

    def test_usefulness_and_recurred_rate_ratios(self):
        s = self._stats(self.project)
        self.assertAlmostEqual(s['usefulness'], self.HELPED_TOTAL / self.HIT_TOTAL, places=9)
        self.assertAlmostEqual(s['recurred_rate'], self.MISS_TOTAL / self.HIT_TOTAL, places=9)

    def test_by_kind_counts_active_only(self):
        s = self._stats(self.project)
        # avoid: 4 active (the retired avoid + nothing else); prefer: 3 active
        # (the superseded prefer excluded); fact: 2 active (retired fact excluded).
        self.assertEqual(s['by_kind'], {'avoid': 4, 'prefer': 3, 'fact': 2})

    def test_top_lessons_ordered_capped_and_active_only(self):
        s = self._stats(self.project)
        top = s['top_lessons']
        # 9 ACTIVE rows but capped at 8.
        self.assertEqual(len(top), 8)
        # Ordered by hit_count desc. ACTIVE hit_counts sorted desc: 10,8,7,5,3,2,1,0(,0).
        hits = [row['hit_count'] for row in top]
        self.assertEqual(hits, sorted(hits, reverse=True))
        self.assertEqual(hits[0], 10)
        # The retired big-hit row (hit=20) MUST NOT appear despite the highest hit_count.
        titles = {row['title'] for row in top}
        self.assertNotIn('retired-bignum', titles)
        self.assertIn('avoid-A-top', titles)
        # Each row carries the documented fields.
        sample = next(r for r in top if r['title'] == 'avoid-A-top')
        for field in (
            'title',
            'kind',
            'agent',
            'confidence',
            'hit_count',
            'helped_count',
            'miss_count',
        ):
            self.assertIn(field, sample)
        self.assertEqual(sample['kind'], 'avoid')
        self.assertEqual(sample['agent'], 'bughunter')
        self.assertEqual(sample['hit_count'], 10)
        self.assertEqual(sample['helped_count'], 6)
        self.assertEqual(sample['miss_count'], 1)

    def test_created_windows(self):
        s = self._stats(self.project)
        self.assertEqual(s['created_last_7d'], self.CREATED_7D)  # 10
        self.assertEqual(s['created_last_30d'], self.CREATED_30D)  # 11

    # ── zero-signal guard ─────────────────────────────────────────────────────
    def test_zero_hits_no_division_error(self):
        """A project WITH lessons but every hit_count==0 → ratios are 0.0, no crash."""
        u = User.objects.create_user('rbs_z', 'rbsz@test.com', 'pw')
        pz = mkproject(name='Z', github_repo='o/z', owner=u)
        Status = _ProjectLesson.LessonStatus
        Kind = _ProjectLesson.Kind
        # Lessons exist (so Sum returns 0, not None) but no signal at all.
        self._lesson(pz, kind=Kind.AVOID, status=Status.ACTIVE, conf=0.6, hit=0, helped=0, miss=0)
        self._lesson(pz, kind=Kind.FACT, status=Status.ACTIVE, conf=0.4, hit=0, helped=0, miss=0)
        s = self._stats(pz)
        self.assertEqual(s['hit_total'], 0)
        self.assertEqual(s['helped_total'], 0)
        self.assertEqual(s['miss_total'], 0)
        self.assertEqual(s['usefulness'], 0.0)
        self.assertEqual(s['recurred_rate'], 0.0)
        # Sanity: active counts still populate; avg over active still works.
        self.assertEqual(s['active'], 2)
        self.assertAlmostEqual(s['avg_confidence'], 0.5, places=9)

    def test_empty_project_all_zeros(self):
        """A project with NO lessons returns a clean all-zeros payload (no crash, no None)."""
        u = User.objects.create_user('rbs_e', 'rbse@test.com', 'pw')
        pe = mkproject(name='E', github_repo='o/e', owner=u)
        s = self._stats(pe)
        self.assertEqual(s['active'], 0)
        self.assertEqual(s['retired'], 0)
        self.assertEqual(s['total'], 0)
        self.assertEqual(s['avg_confidence'], 0.0)  # Avg over empty → None → coalesced to 0.0
        self.assertEqual(s['hit_total'], 0)  # Sum over empty → None → coalesced to 0
        self.assertEqual(s['helped_total'], 0)
        self.assertEqual(s['miss_total'], 0)
        self.assertEqual(s['usefulness'], 0.0)
        self.assertEqual(s['recurred_rate'], 0.0)
        self.assertEqual(s['by_kind'], {'avoid': 0, 'prefer': 0, 'fact': 0})
        self.assertEqual(s['top_lessons'], [])
        self.assertEqual(s['created_last_7d'], 0)
        self.assertEqual(s['created_last_30d'], 0)

    # ── project isolation (unit) ──────────────────────────────────────────────
    def test_project_isolation_unit(self):
        """Project B's high-magnitude lessons must NOT bleed into A's stats."""
        s = self._stats(self.project)
        # If B leaked, sums would jump by 999/1500 and top would show B-leak-canary.
        self.assertEqual(s['hit_total'], self.HIT_TOTAL)
        self.assertEqual(s['helped_total'], self.HELPED_TOTAL)
        self.assertEqual(s['miss_total'], self.MISS_TOTAL)
        self.assertEqual(s['total'], 12)
        self.assertNotIn('B-leak-canary', {r['title'] for r in s['top_lessons']})
        # And B's own stats are scoped to B only.
        sb = self._stats(self.project_b)
        self.assertEqual(sb['active'], 1)
        self.assertEqual(sb['hit_total'], 999 + 500)  # active+retired summed for B
        self.assertEqual({r['title'] for r in sb['top_lessons']}, {'B-leak-canary'})

    # ── endpoint: owner-auth + payload shape ──────────────────────────────────
    def _get(self, project_id):
        return self.client.get(self.URL.format(project_id))

    def test_endpoint_owner_gets_stats_with_mode(self):
        self.project.reasoningbank_mode = 'on'
        self.project.save(update_fields=['reasoningbank_mode'])
        self.client.force_login(self.user_a)
        resp = self._get(self.project.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['mode'], 'on')
        self.assertEqual(body['active'], 9)
        self.assertEqual(body['total'], 12)
        self.assertEqual(body['hit_total'], self.HIT_TOTAL)
        self.assertEqual(body['by_kind'], {'avoid': 4, 'prefer': 3, 'fact': 2})
        self.assertEqual(len(body['top_lessons']), 8)
        self.assertAlmostEqual(body['usefulness'], self.HELPED_TOTAL / self.HIT_TOTAL, places=6)

    def test_endpoint_non_owner_gets_404_no_leak(self):
        """A non-owner GET on A's stats → 404 via get_project_or_404 (no cross-project leak)."""
        self.client.force_login(self.user_b)
        resp = self._get(self.project.id)
        self.assertEqual(resp.status_code, 404, resp.content)

    def test_endpoint_forged_unknown_project_id_404(self):
        self.client.force_login(self.user_a)
        resp = self._get(9_999_999)
        self.assertEqual(resp.status_code, 404, resp.content)

    def test_endpoint_anonymous_rejected(self):
        """No session → ninja default auth rejects (not a silent 200)."""
        resp = self._get(self.project.id)
        self.assertIn(resp.status_code, (401, 403), resp.content)

    def test_endpoint_empty_project_clean_payload(self):
        u = User.objects.create_user('rbs_ee', 'rbsee@test.com', 'pw')
        pe = mkproject(name='EE', github_repo='o/ee', owner=u)
        self.client.force_login(u)
        resp = self._get(pe.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['total'], 0)
        self.assertEqual(body['usefulness'], 0.0)
        self.assertEqual(body['recurred_rate'], 0.0)
        self.assertEqual(body['top_lessons'], [])
