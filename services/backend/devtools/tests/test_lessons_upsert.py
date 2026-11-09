"""ReasoningBank — content hash and upsert/dedup semantics.

`compute_content_hash` normalisation (case, whitespace, tag order), and what a repeat
capture does to the row it matches: exactly one ACTIVE row per hash, body refreshed only
when the new one is LONGER, and confidence left FLAT — repetition is not evidence of
correctness (the retired CONFIDENCE_REINFORCE path). The two signals that DO move
confidence are grounded in a verifier and live in test_lessons_reinforce.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..lessons import compute_content_hash, credit_helped, upsert_lesson
from ..models import Project, ProjectLesson


# ───────────────────────────── content hash ──────────────────────────────────
class ContentHashTest(TestCase):
    def test_hash_is_normalized_and_order_independent(self):
        a = compute_content_hash('Bughunter', 'Avoid', '  My Title ', ['B', 'a'])
        b = compute_content_hash('bughunter', 'avoid', 'my title', ['a', 'b'])
        self.assertEqual(a, b)

    def test_hash_handles_none_safely(self):
        # tags=None and falsy strings must not raise.
        h = compute_content_hash(None, None, None, None)
        self.assertEqual(len(h), 64)  # sha256 hex

    def test_distinct_titles_distinct_hash(self):
        self.assertNotEqual(
            compute_content_hash('a', 'avoid', 'x', []),
            compute_content_hash('a', 'avoid', 'y', []),
        )


# ───────────────────────────── upsert / dedup ────────────────────────────────
class UpsertLessonTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', 'u@t.com', 'pw')
        self.project = Project.objects.create(name='P', owner=self.user)
        self.other = Project.objects.create(name='Q', owner=self.user)

    def _upsert(self, project=None, **kw):
        defaults = dict(
            agent='bughunter',
            kind='avoid',
            title='Do not foo',
            body='short',
            tags=['x'],
            path_globs=['a.py'],
            outcome='failure',
        )
        defaults.update(kw)
        return upsert_lesson(project or self.project, **defaults)

    def test_identical_dedups_and_keeps_confidence_flat(self):
        # Verifier-grounded confidence: an independent re-capture (a repeat the run
        # never recalled) collapses to ONE row but does NOT move confidence — repetition
        # is no longer evidence of correctness (the retired CONFIDENCE_REINFORCE path).
        first = self._upsert()
        self.assertAlmostEqual(first.confidence, 0.5)
        second = self._upsert()
        self.assertEqual(first.id, second.id)
        self.assertEqual(ProjectLesson.objects.filter(project=self.project).count(), 1)
        first.refresh_from_db()
        self.assertAlmostEqual(first.confidence, 0.5, places=6)  # flat, not 0.6

    def test_confidence_capped_at_one_via_credit_helped(self):
        # Repetition no longer raises confidence, so the 1.0 cap is now exercised through
        # the grounded positive signal (credit_helped), not through re-capture.
        l = self._upsert()
        self.assertAlmostEqual(l.confidence, 0.5)
        for _ in range(20):
            credit_helped(self.project, [l.id])
        l.refresh_from_db()
        self.assertLessEqual(l.confidence, 1.0)
        self.assertAlmostEqual(l.confidence, 1.0, places=6)
        # And re-capturing it 20 more times still does NOT push it past the cap (it's flat).
        for _ in range(20):
            self._upsert()
        l.refresh_from_db()
        self.assertAlmostEqual(l.confidence, 1.0, places=6)

    def test_body_refreshed_only_when_longer(self):
        first = self._upsert(body='short')
        # shorter body must NOT overwrite
        self._upsert(body='hi')
        first.refresh_from_db()
        self.assertEqual(first.body, 'short')
        # longer body overwrites
        self._upsert(body='this is a much longer body than before')
        first.refresh_from_db()
        self.assertEqual(first.body, 'this is a much longer body than before')

    def test_dedup_ignores_path_globs_and_outcome(self):
        # content_hash is (agent, kind, title, tags) ONLY — globs/outcome differ but
        # must still dedup to the same row.
        a = self._upsert(path_globs=['a.py'], outcome='failure')
        b = self._upsert(path_globs=['z.py'], outcome='success')
        self.assertEqual(a.id, b.id)

    def test_different_title_creates_new_row(self):
        self._upsert(title='Do not foo')
        self._upsert(title='Do not bar')
        self.assertEqual(ProjectLesson.objects.filter(project=self.project).count(), 2)

    def test_tags_order_dedups_but_tag_set_change_does_not(self):
        a = self._upsert(tags=['a', 'b'])
        b = self._upsert(tags=['b', 'a'])  # same set, reordered → dedup
        self.assertEqual(a.id, b.id)
        c = self._upsert(tags=['a', 'b', 'c'])  # different set → new row
        self.assertNotEqual(a.id, c.id)

    def test_same_title_different_project_are_separate_rows(self):
        a = self._upsert(project=self.project, title='Shared')
        b = self._upsert(project=self.other, title='Shared')
        self.assertNotEqual(a.id, b.id)
        self.assertEqual(ProjectLesson.objects.filter(project=self.project).count(), 1)
        self.assertEqual(ProjectLesson.objects.filter(project=self.other).count(), 1)

    def test_retired_match_is_not_reinforced_but_new_active_created(self):
        # An existing RETIRED row with the same hash must NOT be reinforced — upsert
        # filters status=ACTIVE. A fresh ACTIVE row is created instead.
        retired = self._upsert(title='Recurring')
        retired.status = ProjectLesson.LessonStatus.RETIRED
        retired.save(update_fields=['status'])
        again = self._upsert(title='Recurring')
        self.assertNotEqual(retired.id, again.id)
        self.assertEqual(again.status, ProjectLesson.LessonStatus.ACTIVE)
