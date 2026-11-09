"""Shared fixtures for the `test_lessons*` suites — ReasoningBank, cloud adapter.

The family covers the lessons helper layer (`lessons.py`), the two runner-facing
endpoints (GET/POST /runner/lessons/) and complete_job's recalled_lesson_ids
provenance. High-value invariants, and the module that pins each:

  1. Project isolation — a runner token for project A can NEVER read or write
     project B's lessons; cross-project source_run/source_job ids resolve to None
     (not attached), never leak, never error — test_lessons_api_get,
     test_lessons_api_post, test_lessons_grounding.
  2. Dedup/reinforce semantics of upsert_lesson (content_hash) — test_lessons_upsert.
  3. The two GROUNDED confidence signals: decay/retire on a recalled recurrence,
     credit_helped on a clean run — test_lessons_reinforce, test_lessons_grounding.
  4. recall_lessons ranking + filtering and render_lessons' char cap —
     test_lessons_recall.
  5. POST fail-soft: one bad item never rejects the whole batch — test_lessons_api_post.
  6. Shadow observes but never reinforces — test_lessons_shadow; the one-off cleanup
     of the counters it wrote before the guard existed — test_lessons_reset.

`_mk_lesson` and the POST base lived at the top of the 1,952-line test_lessons.py, so
every topic module would otherwise import its fixtures FROM A TEST MODULE — the habit
that makes such a file unsplittable in the first place (same reason as factories.py and
harness_chat_modes.py). This module is not named `test_*`, so Django never collects it, and
the base it holds carries no test of its own.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..factories import mkproject
from ..models import DevToolsTicket, ProjectLesson, Run, RunJob, RunnerToken


def _mk_lesson(project, **kw):
    """Create an ACTIVE ProjectLesson with sensible defaults, overridable per test."""
    defaults = dict(
        agent='',
        kind=ProjectLesson.Kind.AVOID,
        title='t',
        body='b',
        tags=[],
        path_globs=[],
        outcome=ProjectLesson.Outcome.FAILURE,
        confidence=0.5,
        status=ProjectLesson.LessonStatus.ACTIVE,
    )
    defaults.update(kw)
    return ProjectLesson.objects.create(project=project, **defaults)


# ───────────────────── POST /runner/lessons/ shared fixture ──────────────────
class RunnerLessonsPostBase(TestCase):
    """Project A in mode 'on' with a token, plus project B's own run/job, shared by the
    two POST suites: test_lessons_api_post (capture: isolation + fail-soft) and
    test_lessons_grounding (reinforcement end-to-end). Carries no test of its own."""

    def setUp(self):
        self.client = Client()
        self.user_a = User.objects.create_user('a', 'a@t.com', 'pw')
        self.user_b = User.objects.create_user('b', 'b@t.com', 'pw')
        self.project_a = mkproject(harness=None, name='A', owner=self.user_a)
        self.project_b = mkproject(harness=None, name='B', owner=self.user_b)
        # Mode 'on' EXPLICITLY: reinforcement (decay / credit_helped) only applies when the
        # lessons were actually INJECTED, and only mode 'on' injects. The field defaults to
        # 'shadow', where recalled ids are ignored by design — see ShadowNeverReinforcesTest.
        # This class is about the injected path, so it opts in rather than riding the default.
        self.project_a.reasoningbank_mode = 'on'
        self.project_a.save(update_fields=['reasoningbank_mode'])
        self.token_a = RunnerToken.objects.create(project=self.project_a).token
        # project B's own run + job, used to prove cross-project source ids don't attach.
        self.run_b = Run.objects.create(owner=self.user_b, project=self.project_b)
        self.ticket_b = DevToolsTicket.objects.create(
            id='TB',
            agent='a',
            type='t',
            what_to_do='x',
            owner=self.user_b,
            project=self.project_b,
        )
        self.job_b = RunJob.objects.create(
            ticket=self.ticket_b,
            owner=self.user_b,
            project=self.project_b,
        )

    def _post(self, token, payload, recalled_lesson_ids=None):
        # Slice 2: POST now takes the {recalled_lesson_ids, lessons} wrapper. A bare list
        # is auto-wrapped (lessons=…); pass a dict to drive the wrapper directly.
        if isinstance(payload, dict):
            body = payload
        else:
            body = {'recalled_lesson_ids': recalled_lesson_ids or [], 'lessons': payload}
        return self.client.post(
            '/api/devtools/runner/lessons/',
            data=_json.dumps(body),
            content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )
