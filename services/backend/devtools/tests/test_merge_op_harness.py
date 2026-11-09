"""The cloud merge-op claim carries the resolved harness — A4's follow-through.

`mergecell.py` resolves its conflict model from `data.get('harness')` (the A4 fix),
but the claim never carried the field, so every merge fell to the DEFAULT_TIER
baseline whatever the project selected. `next_merge_op` now sends the SAME resolution
the job claim sends — `_harness_config(project, override=stream.harness)`, provider
aware, session-override honouring (CONTRACT.md: additive, default null, no bump — the
`mark_results` precedent). The local orchestrator's twin is pinned by
`orchestrator/tests/test_streams_merge_harness.py`.
"""

from django.contrib.auth.models import User
from django.test import TestCase, tag

from ..factories import mkproject
from ..models import RunnerToken, RunSession


@tag('desktop')
class MergeOpHarnessTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('mh-user')
        self.project = mkproject(owner=self.user, name='mh', default_branch='main')
        self.token = RunnerToken.objects.create(project=self.project, token='tok-mh')

    def _claim(self):
        return self.client.get(
            '/api/devtools/runner/next-merge-op/',
            HTTP_AUTHORIZATION='Bearer tok-mh',
        )

    def test_merge_claim_carries_the_job_claims_harness_shape(self):
        RunSession.objects.create(
            project=self.project,
            owner=self.user,
            auto_close=False,  # a stream, not an ephemeral session — the claim filters on this
            name='S',
            base_branch='runner/stream-s',
            merge_state=RunSession.MergeState.SYNCING,
        )
        r = self._claim()
        self.assertEqual(r.status_code, 200, r.content)
        op = r.json()
        self.assertIn('harness', op)
        harness = op['harness']
        self.assertIsInstance(harness, dict)
        self.assertTrue(
            any(k.endswith('_model') or k == 'review_model' for k in harness),
            f'harness names no model slot the merge cell could resolve: {sorted(harness)}',
        )


if __name__ == '__main__':
    import unittest

    unittest.main()
