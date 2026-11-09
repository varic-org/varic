"""reset_shadow_reinforcement — the one-off cleanup of what the missing guard wrote.

Post-deploy repair for the counters test_lessons_shadow now prevents: zero helped/miss and
restore the capture-default confidence on every project NOT in mode 'on', while leaving
the recall-side counters (hit_count/last_used_at), RETIRED status and mode-on projects
alone. --dry-run writes nothing.
"""

from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from lessons_core import DEFAULT_CONFIDENCE

from ..harness.lessons import _mk_lesson
from ..models import Project, ProjectLesson


# ─────────────── reset_shadow_reinforcement (one-off contamination cleanup) ──────────
class ResetShadowReinforcementCommandTest(TestCase):
    """Post-deploy cleanup of the counters the missing guard wrote. Zeroes helped/miss and
    restores the capture-default confidence for every project NOT in mode 'on'; leaves
    recall-side counters (hit_count/last_used_at) and RETIRED status alone."""

    def setUp(self):
        self.user = User.objects.create_user('rs', 'rs@t.com', 'pw')
        self.shadow = Project.objects.create(name='SH', owner=self.user)  # default shadow
        self.on = Project.objects.create(name='ON', owner=self.user)
        self.on.reasoningbank_mode = 'on'
        self.on.save(update_fields=['reasoningbank_mode'])

    def _run(self, *args):
        out = StringIO()
        call_command('reset_shadow_reinforcement', *args, stdout=out)
        return out.getvalue()

    def test_resets_contaminated_counters_on_shadow_project(self):
        row = _mk_lesson(
            self.shadow,
            title='dirty',
            confidence=0.1,
            helped_count=3,
            miss_count=2,
            hit_count=7,
            last_used_at=timezone.now(),
        )
        output = self._run()
        row.refresh_from_db()
        self.assertEqual(row.helped_count, 0)
        self.assertEqual(row.miss_count, 0)
        self.assertAlmostEqual(row.confidence, DEFAULT_CONFIDENCE, places=6)
        # recall-side counters are TRUE in shadow (recall really ran) → untouched.
        self.assertEqual(row.hit_count, 7)
        self.assertIsNotNone(row.last_used_at)
        self.assertIn('1/1 lesson row(s) reset', output)

    def test_leaves_mode_on_project_alone(self):
        row = _mk_lesson(self.on, title='earned', confidence=0.9, helped_count=4, miss_count=1)
        output = self._run()
        row.refresh_from_db()
        self.assertAlmostEqual(row.confidence, 0.9, places=6)
        self.assertEqual(row.helped_count, 4)
        self.assertEqual(row.miss_count, 1)
        self.assertIn('1 project(s) skipped', output)

    def test_retired_rows_are_reported_but_keep_their_status(self):
        row = _mk_lesson(
            self.shadow,
            title='retired by bogus decay',
            confidence=0.05,
            miss_count=3,
            status=ProjectLesson.LessonStatus.RETIRED,
        )
        output = self._run()
        row.refresh_from_db()
        self.assertEqual(row.status, ProjectLesson.LessonStatus.RETIRED)  # human call, not ours
        self.assertAlmostEqual(row.confidence, DEFAULT_CONFIDENCE, places=6)
        self.assertIn('1 retired by decay', output)
        self.assertIn('1 retired-by-decay row(s) left as-is', output)

    def test_dry_run_writes_nothing(self):
        row = _mk_lesson(self.shadow, title='dirty', confidence=0.1, helped_count=3, miss_count=2)
        output = self._run('--dry-run')
        row.refresh_from_db()
        self.assertAlmostEqual(row.confidence, 0.1, places=6)
        self.assertEqual(row.helped_count, 3)
        self.assertEqual(row.miss_count, 2)
        self.assertIn('[dry-run]', output)
        self.assertIn('dry-run complete:', output)

    def test_clean_rows_are_not_counted_as_reset(self):
        # Already at the capture default with zeroed counters → nothing to attribute.
        _mk_lesson(self.shadow, title='pristine', confidence=DEFAULT_CONFIDENCE)
        output = self._run()
        self.assertIn('0/1 lesson row(s) reset', output)
        self.assertIn('0 lesson row(s) reset', output)

    def test_local_execution_project_is_included(self):
        # effective mode forces local projects off → they were contaminated too.
        local = Project.objects.create(name='LOC', owner=self.user)
        local.execution_mode = Project.ExecutionMode.LOCAL
        local.reasoningbank_mode = 'on'
        local.save(update_fields=['execution_mode', 'reasoningbank_mode'])
        row = _mk_lesson(local, title='local dirty', confidence=0.1, helped_count=2)
        self._run()
        row.refresh_from_db()
        self.assertEqual(row.helped_count, 0)
        self.assertAlmostEqual(row.confidence, DEFAULT_CONFIDENCE, places=6)
