"""POST /runner/lessons/ — the grounding invariant, end to end through the endpoint.

recalled_lesson_ids and `clean` thread through the wrapper to the two grounded signals:
a recalled lesson whose mistake recurred DECAYS, one that was never recalled stays FLAT,
and a clean run CREDITS the lessons it recalled. A forged id cannot decay another
project's row, and a clean run that also recaptures a recalled lesson nets decay then
credit. The helper-layer half is test_lessons_reinforce.
"""

from ..harness.lessons import RunnerLessonsPostBase, _mk_lesson
from ..lessons import compute_content_hash
from ..models import ProjectLesson


# ───────────── POST /runner/lessons/ reinforcement (the grounding invariant) ──
class RunnerLessonsPostReinforcementTest(RunnerLessonsPostBase):
    """The reinforcement half of RunnerLessonsPostEndpointTest: same fixture, same
    endpoint, but about what a POST does to the confidence of the rows it dedups into
    rather than about what it writes."""

    # ── slice 2: recalled_lesson_ids thread through the wrapper to decay ──
    def _seed_hashed(self, project, *, agent, kind, title, tags, **kw):
        """Seed an ACTIVE lesson whose content_hash matches what upsert_lesson computes,
        so a subsequent identical POST DEDUPS to it (and can decay/reinforce it)."""
        ch = compute_content_hash(agent, kind, title, tags)
        return _mk_lesson(
            project, agent=agent, kind=kind, title=title, tags=tags, content_hash=ch, **kw
        )

    def test_recalled_id_decays_lesson_end_to_end(self):
        # Seed an ACTIVE lesson, then POST the SAME content with its id in
        # recalled_lesson_ids → it must decay (confidence −0.2, miss_count +1).
        seed = self._seed_hashed(
            self.project_a,
            agent='bughunter',
            kind='avoid',
            title='recurring race',
            body='b',
            tags=['queue'],
            confidence=0.5,
        )
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [seed.id],
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'recurring race',
                        'body': 'b',
                        'tags': ['queue'],
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'saved': 1})
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.3, places=6)
        self.assertEqual(seed.miss_count, 1)
        self.assertIsNotNone(seed.last_recurred_at)

    def test_not_recalled_id_stays_flat_end_to_end(self):
        # Not in recalled_lesson_ids and clean omitted → neither decay nor helped credit
        # nor the retired reinforce: confidence stays flat end-to-end.
        seed = self._seed_hashed(
            self.project_a,
            agent='bughunter',
            kind='avoid',
            title='recurring race',
            body='b',
            tags=['queue'],
            confidence=0.5,
        )
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [],  # not recalled → flat
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'recurring race',
                        'body': 'b',
                        'tags': ['queue'],
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.5, places=6)  # flat, NOT 0.6
        self.assertEqual(seed.miss_count, 0)
        self.assertEqual(seed.helped_count, 0)

    def test_forged_recalled_id_cannot_decay_other_project_lesson(self):
        # A lesson in project B. Token A posts B's lesson id in recalled_lesson_ids.
        # Because dedup is project-scoped to A, A's post can NEVER touch B's row — the
        # id resolves within A's project only. Project isolation holds for decay too.
        b_lesson = self._seed_hashed(
            self.project_b,
            agent='bughunter',
            kind='avoid',
            title='B private',
            body='b',
            tags=['queue'],
            confidence=0.5,
        )
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [b_lesson.id],  # forged: B's id
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'B private',
                        'body': 'b',
                        'tags': ['queue'],
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        b_lesson.refresh_from_db()
        # B's lesson is untouched (no decay, no miss) — A's post created its OWN row.
        self.assertAlmostEqual(b_lesson.confidence, 0.5, places=6)
        self.assertEqual(b_lesson.miss_count, 0)
        self.assertEqual(b_lesson.status, ProjectLesson.LessonStatus.ACTIVE)
        # A got its own fresh row in project A.
        self.assertTrue(
            ProjectLesson.objects.filter(project=self.project_a, title='B private').exists()
        )

    def test_default_wrapper_recalled_ids_empty(self):
        # Omitting recalled_lesson_ids → defaults to [] → flat path (no decay, no credit).
        seed = self._seed_hashed(
            self.project_a, agent='x', kind='avoid', title='t', body='b', tags=[], confidence=0.5
        )
        resp = self._post(
            self.token_a, {'lessons': [{'agent': 'x', 'kind': 'avoid', 'title': 't', 'body': 'b'}]}
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.5, places=6)  # flat, not decayed/reinforced

    # ── slice 3: clean=True is the ONLY thing that credits helped ────────────────
    def test_clean_true_credits_recalled_lessons(self):
        # A CLEAN run (clean=True) credits every recalled lesson: helped_count +1,
        # confidence +0.1. The recalled lesson's content is NOT in the posted batch
        # (a clean run produced no findings about it) — pure positive signal.
        recalled = _mk_lesson(self.project_a, title='helped me', agent='bughunter', confidence=0.5)
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [recalled.id],
                'clean': True,
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'fact',
                        'title': 'unrelated note',
                        'body': 'something new learned this clean run',
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        recalled.refresh_from_db()
        self.assertEqual(recalled.helped_count, 1)
        self.assertAlmostEqual(recalled.confidence, 0.6, places=6)
        self.assertEqual(recalled.miss_count, 0)  # clean ⇒ no decay

    def test_clean_false_gives_no_helped_credit(self):
        # Same shape but clean=False → recalled lesson is NOT credited (no helped_count,
        # no confidence bump). This is the asymmetry: only a verified-clean run credits.
        recalled = _mk_lesson(
            self.project_a, title='not credited', agent='bughunter', confidence=0.5
        )
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [recalled.id],
                'clean': False,
                'lessons': [
                    {'agent': 'bughunter', 'kind': 'fact', 'title': 'unrelated note', 'body': 'x'}
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        recalled.refresh_from_db()
        self.assertEqual(recalled.helped_count, 0)
        self.assertAlmostEqual(recalled.confidence, 0.5, places=6)

    def test_clean_omitted_defaults_to_no_credit(self):
        # Back-compat: an older runner that never sends `clean` → defaults False → no
        # helped credit. (Protects against silently crediting on every legacy capture.)
        recalled = _mk_lesson(self.project_a, title='legacy', agent='bughunter', confidence=0.5)
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [recalled.id],
                'lessons': [{'agent': 'bughunter', 'kind': 'fact', 'title': 'n', 'body': 'x'}],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        recalled.refresh_from_db()
        self.assertEqual(recalled.helped_count, 0)
        self.assertAlmostEqual(recalled.confidence, 0.5, places=6)

    def test_clean_credit_is_project_isolated(self):
        # Token A posts a clean run with project B's lesson id forged into
        # recalled_lesson_ids. credit_helped is project-scoped → B's lesson is untouched.
        b_lesson = _mk_lesson(self.project_b, title='B helped?', agent='bughunter', confidence=0.5)
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [b_lesson.id],  # forged: B's id
                'clean': True,
                'lessons': [{'agent': 'bughunter', 'kind': 'fact', 'title': 'n', 'body': 'x'}],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        b_lesson.refresh_from_db()
        self.assertEqual(b_lesson.helped_count, 0)  # cross-project: no credit
        self.assertAlmostEqual(b_lesson.confidence, 0.5, places=6)

    def test_clean_credit_only_active(self):
        # A clean run can't resurrect/credit a RETIRED recalled lesson (credit_helped
        # filters ACTIVE). Guards against reviving lessons recall already stopped showing.
        retired = _mk_lesson(
            self.project_a,
            title='ghost',
            agent='bughunter',
            confidence=0.5,
            status=ProjectLesson.LessonStatus.RETIRED,
        )
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [retired.id],
                'clean': True,
                'lessons': [{'agent': 'bughunter', 'kind': 'fact', 'title': 'n', 'body': 'x'}],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        retired.refresh_from_db()
        self.assertEqual(retired.helped_count, 0)
        self.assertAlmostEqual(retired.confidence, 0.5, places=6)
        self.assertEqual(retired.status, ProjectLesson.LessonStatus.RETIRED)

    def test_grounding_invariant_three_branches(self):
        """The slice-3 grounding model in ONE test, to make it legible:
          (1) recalled into a CLEAN run        → confidence UP   (+0.1, helped +1)
          (2) recalled but the mistake RECURRED → confidence DOWN (−0.2, miss +1)  [clean=False]
          (3) merely re-captured, not recalled  → FLAT (no move)
        All three drive through the real POST endpoint, exactly as the runner does."""
        helped = self._seed_hashed(
            self.project_a,
            agent='bughunter',
            kind='avoid',
            title='H',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        recurred = self._seed_hashed(
            self.project_a,
            agent='bughunter',
            kind='avoid',
            title='R',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        flat = self._seed_hashed(
            self.project_a,
            agent='bughunter',
            kind='avoid',
            title='F',
            body='b',
            tags=['t'],
            confidence=0.5,
        )

        # Branch (1): clean run, H recalled, H's content NOT re-captured → pure help.
        self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [helped.id],
                'clean': True,
                'lessons': [{'agent': 'bughunter', 'kind': 'fact', 'title': 'new', 'body': 'x'}],
            },
        )
        # Branch (2): dirty run (clean=False), R recalled AND its mistake recurred (its
        # exact content is re-captured) → decay. clean=False ⇒ no offsetting credit.
        self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [recurred.id],
                'clean': False,
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'R',
                        'body': 'b',
                        'tags': ['t'],
                    }
                ],
            },
        )
        # Branch (3): F re-captured but NOT recalled, not clean → flat.
        self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [],
                'clean': False,
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'F',
                        'body': 'b',
                        'tags': ['t'],
                    }
                ],
            },
        )

        helped.refresh_from_db()
        recurred.refresh_from_db()
        flat.refresh_from_db()
        self.assertAlmostEqual(helped.confidence, 0.6, places=6)  # UP
        self.assertEqual(helped.helped_count, 1)
        self.assertAlmostEqual(recurred.confidence, 0.3, places=6)  # DOWN
        self.assertEqual(recurred.miss_count, 1)
        self.assertAlmostEqual(flat.confidence, 0.5, places=6)  # FLAT
        self.assertEqual(flat.helped_count, 0)
        self.assertEqual(flat.miss_count, 0)

    def test_clean_run_that_recaptures_a_recalled_lesson_nets_decay_then_credit(self):
        """Adversarial corner: a CLEAN run (clean=True) that ALSO re-captures the recalled
        lesson's exact content. upsert_lesson decays it (id ∈ recalled), THEN credit_helped
        credits it. Document the actual net (−0.2 then +0.1 = −0.1) so the ordering is
        pinned. In practice a clean run has no findings so it won't re-emit an 'avoid', but
        a distilled lesson could collide — this proves no crash and a defined result."""
        seed = self._seed_hashed(
            self.project_a,
            agent='bughunter',
            kind='avoid',
            title='collide',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._post(
            self.token_a,
            {
                'recalled_lesson_ids': [seed.id],
                'clean': True,
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'collide',
                        'body': 'b',
                        'tags': ['t'],
                    }
                ],
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        # decay (−0.2) applied in upsert, then helped (+0.1) in credit_helped → 0.4.
        self.assertAlmostEqual(seed.confidence, 0.4, places=6)
        self.assertEqual(seed.miss_count, 1)
        self.assertEqual(seed.helped_count, 1)
