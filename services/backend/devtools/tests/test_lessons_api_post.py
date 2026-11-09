"""POST /runner/lessons/ — capture: project isolation, fail-soft, batch dedup.

A batch is written to the TOKEN's project and nowhere else; cross-project, nonexistent
and garbage source_run/source_job ids resolve to None rather than attaching or raising,
so one bad item never rejects the batch. The reinforcement half of this endpoint — what
recalled_lesson_ids and clean do to the rows a batch dedups into — is test_lessons_grounding;
both suites share the fixture in harness_lessons.RunnerLessonsPostBase.
"""

import json as _json

from ..harness.lessons import RunnerLessonsPostBase
from ..models import ProjectLesson


# ───────────────────────── POST /runner/lessons/ isolation + fail-soft ───────
class RunnerLessonsPostEndpointTest(RunnerLessonsPostBase):
    def test_post_writes_to_token_project_only(self):
        resp = self._post(
            self.token_a,
            [
                {'agent': 'bughunter', 'kind': 'avoid', 'title': 'New A lesson', 'body': 'x'},
            ],
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'saved': 1})
        self.assertEqual(ProjectLesson.objects.filter(project=self.project_a).count(), 1)
        self.assertEqual(ProjectLesson.objects.filter(project=self.project_b).count(), 0)

    def test_cross_project_source_ids_resolve_to_none(self):
        # source_run_id / source_job_id belong to project B; token is project A.
        # They must NOT attach (resolve to None) and must NOT error.
        resp = self._post(
            self.token_a,
            [
                {
                    'agent': 'bughunter',
                    'kind': 'avoid',
                    'title': 'isolated',
                    'body': 'x',
                    'source_run_id': self.run_b.id,
                    'source_job_id': str(self.job_b.id),
                }
            ],
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        lesson = ProjectLesson.objects.get(project=self.project_a, title='isolated')
        self.assertIsNone(lesson.source_run_id)
        self.assertIsNone(lesson.source_job_id)

    def test_nonexistent_source_ids_resolve_to_none(self):
        resp = self._post(
            self.token_a,
            [
                {
                    'agent': 'x',
                    'kind': 'avoid',
                    'title': 'ghost',
                    'body': 'x',
                    'source_run_id': 999999,
                    'source_job_id': '888888',
                }
            ],
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        lesson = ProjectLesson.objects.get(project=self.project_a, title='ghost')
        self.assertIsNone(lesson.source_run_id)
        self.assertIsNone(lesson.source_job_id)

    def test_garbage_source_job_id_does_not_break_batch(self):
        # source_job_id is a str field; non-numeric must be caught (TypeError/ValueError)
        # and the lesson still saved.
        resp = self._post(
            self.token_a,
            [
                {
                    'agent': 'x',
                    'kind': 'avoid',
                    'title': 'badjob',
                    'body': 'x',
                    'source_job_id': 'not-a-number',
                }
            ],
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'saved': 1})
        self.assertTrue(
            ProjectLesson.objects.filter(project=self.project_a, title='badjob').exists()
        )

    def test_batch_dedups_server_side(self):
        payload = [
            {'agent': 'x', 'kind': 'avoid', 'title': 'dupe', 'body': 'aaa'},
            {'agent': 'x', 'kind': 'avoid', 'title': 'dupe', 'body': 'bbbbbbbbb'},
        ]
        resp = self._post(self.token_a, payload)
        self.assertEqual(resp.json(), {'saved': 2})  # both processed
        # ...but dedup collapses to one row, body = the longer one.
        rows = ProjectLesson.objects.filter(project=self.project_a, title='dupe')
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().body, 'bbbbbbbbb')

    def test_empty_batch_is_ok(self):
        resp = self._post(self.token_a, [])
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'saved': 0})

    def test_post_without_token_is_401(self):
        resp = self.client.post(
            '/api/devtools/runner/lessons/',
            data=_json.dumps([{'title': 'x'}]),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 401)
