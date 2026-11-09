"""Shadow observes, never reinforces — cloud parity with the orchestrator (R114).

Shadow is the EVALUATION vehicle, so this is a gate rather than a nicety: in mode
'shadow' (and 'off') nothing was INJECTED into the prompt, so recalled ids must decay
nothing and credit nothing — shipped shadow retired lessons that had never been in a
prompt and credited helped_count to lessons nobody read, corrupting the very data it
exists to collect. Mode is resolved from the RUN SNAPSHOT where there is one, falling
back to the project; a foreign run cannot unlock reinforcement, and a local-execution
project is forced off. Capture itself is unaffected — shadow still records lessons.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..factories import mkproject
from ..harness.lessons import _mk_lesson
from ..lessons import compute_content_hash
from ..models import Project, ProjectLesson, Run, RunnerToken


# ───────────── shadow never reinforces (cloud parity with the orchestrator) ──────────
class ShadowNeverReinforcesTest(TestCase):
    """`recalled_lesson_ids` mean "these lessons WERE IN THE PROMPT". Only mode 'on'
    injects; shadow COMPUTES recall and injects nowhere, so honouring its ids charges
    lessons for outcomes they could not have influenced — corrupting the very data shadow
    mode exists to collect. POST /runner/lessons/ therefore empties recalled_ids unless the
    effective mode is 'on' (parity with services/orchestrator/app.py).

    Mode comes from the RUN SNAPSHOT stamped at claim (`Run.reasoningbank_mode`) so a
    mid-flight project toggle can't retroactively rewrite an in-flight run; the project's
    current effective mode is the fallback when no run resolves.

    CAPTURE is unaffected in every mode — shadow still learns, it just never reinforces."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user('sh', 'sh@t.com', 'pw')
        self.project = mkproject(harness=None, name='S', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.other_user = User.objects.create_user('sh2', 'sh2@t.com', 'pw')
        self.other_project = mkproject(harness=None, name='S2', owner=self.other_user)

    # ── helpers (mirror RunnerLessonsPostEndpointTest) ───────────────────────────
    def _set_mode(self, mode):
        self.project.reasoningbank_mode = mode
        self.project.save(update_fields=['reasoningbank_mode'])

    def _mk_run(self, mode, project=None):
        return Run.objects.create(
            owner=self.user, project=project or self.project, reasoningbank_mode=mode
        )

    def _seed_hashed(self, project, *, agent, kind, title, tags, **kw):
        ch = compute_content_hash(agent, kind, title, tags)
        return _mk_lesson(
            project, agent=agent, kind=kind, title=title, tags=tags, content_hash=ch, **kw
        )

    def _post(self, body):
        return self.client.post(
            '/api/devtools/runner/lessons/',
            data=_json.dumps(body),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def _recapture(self, seed, *, recalled=True, clean=False, source_run_id=None):
        """POST the seed's EXACT content back (so it dedup-hits) with its id recalled."""
        item = {
            'agent': seed.agent,
            'kind': seed.kind,
            'title': seed.title,
            'body': seed.body,
            'tags': seed.tags,
        }
        if source_run_id is not None:
            item['source_run_id'] = source_run_id
        return self._post(
            {
                'recalled_lesson_ids': [seed.id] if recalled else [],
                'clean': clean,
                'lessons': [item],
            }
        )

    def _assert_untouched(self, seed):
        """Byte-identical reinforcement state: no decay, no retire, no credit."""
        before = (
            seed.confidence,
            seed.miss_count,
            seed.helped_count,
            seed.last_recurred_at,
            seed.status,
        )
        seed.refresh_from_db()
        self.assertEqual(
            (
                seed.confidence,
                seed.miss_count,
                seed.helped_count,
                seed.last_recurred_at,
                seed.status,
            ),
            before,
        )

    # ── mode ≠ 'on' → no decay, no retire ────────────────────────────────────────
    def test_shadow_recalled_dedup_hit_does_not_decay(self):
        self._set_mode('shadow')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='recurring race',
            body='b',
            tags=['queue'],
            confidence=0.5,
        )
        resp = self._recapture(seed)
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)
        self.assertIsNone(seed.last_recurred_at)

    def test_off_recalled_dedup_hit_does_not_decay(self):
        self._set_mode('off')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='recurring race',
            body='b',
            tags=['queue'],
            confidence=0.5,
        )
        resp = self._recapture(seed)
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)

    def test_shadow_never_retires_a_lesson_on_the_floor(self):
        # The sharpest form of the bug: a lesson one decay away from RETIRE_FLOOR was
        # retired by shadow runs without ever appearing in a prompt.
        self._set_mode('shadow')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='fragile',
            body='b',
            tags=['t'],
            confidence=0.3,
        )
        resp = self._recapture(seed)
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertEqual(seed.status, ProjectLesson.LessonStatus.ACTIVE)
        self.assertAlmostEqual(seed.confidence, 0.3, places=6)

    # ── mode ≠ 'on' → no helped credit ───────────────────────────────────────────
    def test_shadow_clean_run_does_not_credit_helped(self):
        self._set_mode('shadow')
        recalled = _mk_lesson(self.project, title='helped me?', agent='bughunter', confidence=0.5)
        resp = self._post(
            {
                'recalled_lesson_ids': [recalled.id],
                'clean': True,
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'fact',
                        'title': 'new note',
                        'body': 'learned this shadow run',
                    }
                ],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(recalled)

    def test_off_clean_run_does_not_credit_helped(self):
        self._set_mode('off')
        recalled = _mk_lesson(self.project, title='helped me?', agent='bughunter', confidence=0.5)
        resp = self._post(
            {
                'recalled_lesson_ids': [recalled.id],
                'clean': True,
                'lessons': [{'agent': 'bughunter', 'kind': 'fact', 'title': 'n', 'body': 'x'}],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(recalled)

    # ── mode 'on' → the working path is UNCHANGED (regression guard) ─────────────
    def test_on_still_decays(self):
        self._set_mode('on')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='recurring race',
            body='b',
            tags=['queue'],
            confidence=0.5,
        )
        resp = self._recapture(seed)
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.3, places=6)
        self.assertEqual(seed.miss_count, 1)
        self.assertIsNotNone(seed.last_recurred_at)

    def test_on_still_credits_helped(self):
        self._set_mode('on')
        recalled = _mk_lesson(self.project, title='helped me', agent='bughunter', confidence=0.5)
        resp = self._post(
            {
                'recalled_lesson_ids': [recalled.id],
                'clean': True,
                'lessons': [{'agent': 'bughunter', 'kind': 'fact', 'title': 'n', 'body': 'x'}],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        recalled.refresh_from_db()
        self.assertEqual(recalled.helped_count, 1)
        self.assertAlmostEqual(recalled.confidence, 0.6, places=6)

    # ── Run snapshot beats the project's CURRENT field (both directions) ─────────
    def test_run_snapshot_shadow_beats_project_on(self):
        # The project was flipped to 'on' mid-flight; the run was claimed under shadow and
        # injected nothing. The snapshot is the truth about what this run saw.
        self._set_mode('on')
        run = self._mk_run('shadow')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='midflight',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed, source_run_id=run.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)

    def test_run_snapshot_on_beats_project_shadow(self):
        # Inverse: claimed under 'on' (lessons WERE injected), project since flipped to
        # shadow. The run's outcome is still evidence about those lessons → reinforce.
        self._set_mode('shadow')
        run = self._mk_run('on')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='midflight',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed, source_run_id=run.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.3, places=6)
        self.assertEqual(seed.miss_count, 1)

    def test_snapshot_resolved_from_a_later_batch_item(self):
        # Only some items carry provenance; the first one that RESOLVES decides.
        self._set_mode('shadow')
        run = self._mk_run('on')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='second',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._post(
            {
                'recalled_lesson_ids': [seed.id],
                'clean': False,
                'lessons': [
                    {'agent': 'bughunter', 'kind': 'fact', 'title': 'no provenance', 'body': 'x'},
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'second',
                        'body': 'b',
                        'tags': ['t'],
                        'source_run_id': run.id,
                    },
                ],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.3, places=6)

    # ── fallback: no run resolves → the project's effective mode decides ─────────
    def test_no_source_run_id_falls_back_to_project_mode_shadow(self):
        self._set_mode('shadow')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='nofallback',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed)  # no source_run_id at all
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)

    def test_no_source_run_id_falls_back_to_project_mode_on(self):
        self._set_mode('on')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='nofallback',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed)
        self.assertEqual(resp.status_code, 200, resp.content)
        seed.refresh_from_db()
        self.assertAlmostEqual(seed.confidence, 0.3, places=6)

    def test_unknown_source_run_id_falls_back_to_project_mode(self):
        self._set_mode('shadow')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='ghostrun',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed, source_run_id=999999)
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)

    def test_foreign_run_snapshot_cannot_unlock_reinforcement(self):
        # A run id belonging to ANOTHER project, stamped 'on'. Resolution is project-scoped,
        # so it must not resolve — the poster's own shadow mode still governs. (Otherwise a
        # forged id would be a way to buy reinforcement in shadow.)
        self._set_mode('shadow')
        foreign_run = self._mk_run('on', project=self.other_project)
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='foreign',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed, source_run_id=foreign_run.id)
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)

    def test_local_execution_project_is_forced_off(self):
        # effective_reasoningbank_mode() forces local projects off; the fallback path must
        # read the EFFECTIVE mode, not the raw field.
        self.project.execution_mode = Project.ExecutionMode.LOCAL
        self.project.reasoningbank_mode = 'on'
        self.project.save(update_fields=['execution_mode', 'reasoningbank_mode'])
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='localproj',
            body='b',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._recapture(seed)
        self.assertEqual(resp.status_code, 200, resp.content)
        self._assert_untouched(seed)

    # ── capture itself is UNCHANGED in shadow ───────────────────────────────────
    def test_shadow_still_captures_new_lessons(self):
        self._set_mode('shadow')
        resp = self._post(
            {
                'recalled_lesson_ids': [1, 2, 3],  # ignored for reinforcement, not for capture
                'lessons': [
                    {'agent': 'bughunter', 'kind': 'avoid', 'title': 'one', 'body': 'x'},
                    {'agent': 'bughunter', 'kind': 'prefer', 'title': 'two', 'body': 'y'},
                ],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'saved': 2})
        self.assertEqual(ProjectLesson.objects.filter(project=self.project).count(), 2)

    def test_shadow_dedup_hit_still_refreshes_a_longer_body(self):
        # The non-recalled REFRESH_BODY branch is capture, not reinforcement — it must
        # survive the guard (the guard empties recalled_ids; it does not skip the upsert).
        self._set_mode('shadow')
        seed = self._seed_hashed(
            self.project,
            agent='bughunter',
            kind='avoid',
            title='grow',
            body='short',
            tags=['t'],
            confidence=0.5,
        )
        resp = self._post(
            {
                'recalled_lesson_ids': [seed.id],
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'grow',
                        'body': 'a much longer body',
                        'tags': ['t'],
                    }
                ],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'saved': 1})
        seed.refresh_from_db()
        self.assertEqual(seed.body, 'a much longer body')  # captured
        self.assertEqual(seed.miss_count, 0)  # but NOT reinforced
        self.assertAlmostEqual(seed.confidence, 0.5, places=6)

    def test_shadow_source_run_still_attaches_to_captured_lesson(self):
        # Provenance resolution is untouched by the guard.
        self._set_mode('shadow')
        run = self._mk_run('shadow')
        resp = self._post(
            {
                'recalled_lesson_ids': [],
                'lessons': [
                    {
                        'agent': 'bughunter',
                        'kind': 'avoid',
                        'title': 'prov',
                        'body': 'x',
                        'source_run_id': run.id,
                    }
                ],
            }
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        lesson = ProjectLesson.objects.get(project=self.project, title='prov')
        self.assertEqual(lesson.source_run_id, run.id)
