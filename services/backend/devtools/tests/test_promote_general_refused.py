"""General chat creates NOTHING: promoting a General conversation into a stream is refused —
cloud twin of orchestrator.tests.test_promote_general_refused (Ashwani 2026-09-23,
GENERAL_CHAT_SPLIT_PLAN Phase 1 revision — R407 proposal).

DB-GATED: Django TestCases needing the Postgres `db` host.
Run: infra/scripts/backend_tests.sh devtools.tests.test_promote_general_refused

Same setup as test_streams_2's promote case, which today gets a 200 for exactly this
request. A 4xx naming the reason, no RunSession, no seed conversation.
"""

import json

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import DevToolsConversation, RunSession


class PromoteGeneralRefusedTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('promote-u', 'p@t.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)

    def test_promoting_a_general_conversation_is_refused_and_creates_nothing(self):
        conv = DevToolsConversation.objects.create(
            owner=self.user, project=self.project, model='claude-haiku-4-5-20251001', title='t'
        )
        r = self.client.post(
            f'/api/devtools/conversations/{conv.id}/promote/?project_id={self.project.id}',
            data=json.dumps({'name': 'P'}),
            content_type='application/json',
        )
        self.assertTrue(400 <= r.status_code < 500, f'{r.status_code}: {r.content[:200]}')
        self.assertIn('stream', r.json()['detail'].lower())
        self.assertEqual(RunSession.objects.count(), 0)
        self.assertEqual(DevToolsConversation.objects.count(), 1, 'no seed conversation')
