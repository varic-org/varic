"""A chat effort may only be one the model's catalog ladder carries: off it, a 400 before any
row is written or any vendor is called.

    infra/scripts/backend_tests.sh devtools.tests.test_chat_effort
"""

import json as _json

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..models import DevToolsConversation


class ChatEffortTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ce_user', 'ce@test.com', 'pw')
        self.project = mkproject(name='Y', github_repo='o/s', owner=self.user)
        self.client.force_login(self.user)

    def test_chat_off_ladder_effort_is_a_400_before_any_row(self):
        """An off-ladder chat effort must 400 BEFORE any conversation/message
        row is written or any Anthropic call is made (mirror of the model
        guard). 'turbo' is on nobody's ladder; 'none' is GPT's, not Haiku's."""

        for payload in (
            {'message': 'hi', 'model': 'claude-opus-5-5', 'effort': 'turbo'},
            {'message': 'hi', 'model': 'claude-haiku-5-5', 'effort': 'none'},
        ):
            resp = self.client.post(
                f'/api/devtools/chat/stream/?project_id={self.project.id}',
                data=_json.dumps(payload),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400, resp.content)
            self.assertIn('effort', resp.json()['detail'])
        self.assertEqual(DevToolsConversation.objects.filter(project=self.project).count(), 0)

    def test_chat_stream_off_ladder_effort_is_a_400_before_the_stream(self):
        resp = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=_json.dumps({'message': 'hi', 'model': 'claude-opus-5-5', 'effort': 'turbo'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('effort', resp.json()['detail'])
