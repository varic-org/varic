"""GET /runner/lessons/ — project isolation and hit accounting.

The project is never a parameter: the endpoint reads `request.auth.project`, so a leak
is not filtered out, it is inexpressible — an injected ?project_id= cannot reach another
project's rows. Also pins no-store caching, the 401 without a token, the kind/tags/paths
re-ranking through HTTP, and count_hit: one ticket is ONE hit across both recalls.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import Client, TestCase

from ..factories import mkproject
from ..harness.lessons import _mk_lesson
from ..models import ProjectLesson, RunnerToken


# ───────────────────────── GET /runner/lessons/ isolation ────────────────────
class RunnerLessonsGetEndpointTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.user_a = User.objects.create_user('a', 'a@t.com', 'pw')
        self.user_b = User.objects.create_user('b', 'b@t.com', 'pw')
        self.project_a = mkproject(harness=None, name='A', owner=self.user_a)
        self.project_b = mkproject(harness=None, name='B', owner=self.user_b)
        self.token_a = RunnerToken.objects.create(project=self.project_a).token
        self.token_b = RunnerToken.objects.create(project=self.project_b).token
        _mk_lesson(self.project_a, title='A-lesson', body='secret-A', agent='bughunter')
        _mk_lesson(self.project_b, title='B-lesson', body='secret-B', agent='bughunter')

    def _get(self, token, qs=''):
        return self.client.get(
            f'/api/devtools/runner/lessons/{qs}',
            HTTP_AUTHORIZATION=f'Bearer {token}',
        )

    def test_token_a_sees_only_project_a(self):
        body = self._get(self.token_a).json()
        self.assertIn('A-lesson', body['rendered'])
        self.assertNotIn('B-lesson', _json.dumps(body))
        self.assertNotIn('secret-B', _json.dumps(body))
        titles = [l['title'] for l in body['lessons']]
        self.assertEqual(titles, ['A-lesson'])

    def test_no_project_id_param_can_leak_cross_project(self):
        # Even if the caller tries to inject project_id, project is token-derived only.
        body = self._get(self.token_a, qs=f'?project_id={self.project_b.id}').json()
        self.assertNotIn('B-lesson', _json.dumps(body))

    def test_cache_control_no_store(self):
        resp = self._get(self.token_a)
        self.assertEqual(resp['Cache-Control'], 'no-store')

    def test_no_token_is_401(self):
        resp = self.client.get('/api/devtools/runner/lessons/')
        self.assertEqual(resp.status_code, 401)

    def test_get_marks_recalled(self):
        l = ProjectLesson.objects.get(project=self.project_a)
        self.assertEqual(l.hit_count, 0)
        ids = self._get(self.token_a).json()['ids']
        self.assertEqual(ids, [l.id])
        l.refresh_from_db()
        self.assertEqual(l.hit_count, 1)
        self.assertIsNotNone(l.last_used_at)

    def test_count_hit_zero_returns_lessons_without_a_hit(self):
        # The reviewers' SECONDARY recall: same lessons back, no hit recorded. Counting it
        # gave avoid-kind lessons twice the denominator of prefer/fact, so usefulness =
        # helped/hit was not comparable across kinds (MEMORY_PHASE0_SPECS.md §S1.8).
        l = ProjectLesson.objects.get(project=self.project_a)
        body = self._get(self.token_a, qs='?count_hit=0').json()
        self.assertEqual(body['ids'], [l.id])  # still returned…
        l.refresh_from_db()
        self.assertEqual(l.hit_count, 0)  # …but not counted
        self.assertIsNone(l.last_used_at)

    def test_absent_count_hit_still_counts(self):
        # Defaulted: an older runner that never sends the param keeps today's behaviour.
        l = ProjectLesson.objects.get(project=self.project_a)
        self._get(self.token_a)
        l.refresh_from_db()
        self.assertEqual(l.hit_count, 1)

    def test_one_ticket_is_one_hit_across_both_recalls(self):
        # The runner's real per-ticket pair: implementer recall (counted) + reviewer recall
        # narrowed to kind=avoid (not counted). The pair must leave hit_count at 1.
        l = ProjectLesson.objects.get(project=self.project_a)
        self._get(self.token_a, qs='?agent=bughunter')
        self._get(self.token_a, qs='?agent=bughunter&kind=avoid&count_hit=0')
        l.refresh_from_db()
        self.assertEqual(l.hit_count, 1)

    def test_kind_filter_through_endpoint(self):
        _mk_lesson(self.project_a, title='fact-A', kind=ProjectLesson.Kind.FACT, agent='bughunter')
        body = self._get(self.token_a, qs='?kind=fact').json()
        titles = [l['title'] for l in body['lessons']]
        self.assertEqual(titles, ['fact-A'])

    # ── slice 2: tags/paths query params drive relevance ranking ──
    def test_tags_param_reranks_through_endpoint(self):
        # The seeded 'A-lesson' (no tags) vs a tagged one; ?tags=queue must float the
        # tagged one to the top even with lower confidence.
        _mk_lesson(
            self.project_a, title='tagged', agent='bughunter', tags=['queue'], confidence=0.1
        )
        body = self._get(self.token_a, qs='?agent=bughunter&tags=queue,races').json()
        self.assertEqual(body['lessons'][0]['title'], 'tagged')

    def test_paths_param_reranks_through_endpoint(self):
        _mk_lesson(
            self.project_a,
            title='pathy',
            agent='bughunter',
            path_globs=['services/runner/main.py'],
            confidence=0.1,
        )
        body = self._get(self.token_a, qs='?agent=bughunter&paths=services/runner/main.py').json()
        self.assertEqual(body['lessons'][0]['title'], 'pathy')

    def test_blank_and_whitespace_tags_paths_are_ignored(self):
        # Empty/comma-only/whitespace params must not crash and must not match anything.
        resp = self._get(self.token_a, qs='?tags=,,%20,&paths=%20,')
        self.assertEqual(resp.status_code, 200)
        # A-lesson (the only seeded one) still returned; no exception from empty hints.
        self.assertIn('A-lesson', resp.json()['rendered'])
