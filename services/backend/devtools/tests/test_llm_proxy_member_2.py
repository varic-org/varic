"""A member's team pass, end to end and in its own words.

  * Gemini on a pass: the base URL `team_pass.mint` hands out, held by the desktop's
    `team_link`, dialled by `llm_core` and served by the proxy's route table -- one version
    segment, never two;
  * a refusal to a pass names the workspace, never a project the pass has none of.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_llm_proxy_member_2
"""

from unittest import mock
from urllib.parse import urlsplit

import httpx
from django.contrib.auth.models import User
from django.test import override_settings

from boxlink import llm_limits
from devtools import team_link, team_pass, vendor_route
from devtools.factories import workspace_for
from devtools.models import WorkspaceCredential
from llm_core.providers import vendor_complete

from .test_llm_proxy import json_reply
from .test_llm_proxy_member import MemberPassTestCase

GEMINI = {'candidates': [{'content': {'parts': [{'text': 'ok'}]}}]}


@override_settings(PUBLIC_APP_URL='https://varic.test')
class GeminiOnAPass(MemberPassTestCase):
    def test_llm_core_reaches_google_through_the_pass_the_hosted_side_mints(self):
        handed = team_pass.mint(self.user, self.ws)
        self.assertEqual(handed['base_urls']['google'], 'https://varic.test/llm/google/v1beta')
        here = workspace_for(User.objects.create(username='desktop'))
        team_link.push({'id': self.ws.id, 'name': 'Acme'}, handed, '')
        self.addCleanup(team_link.forget)
        with override_settings(VARIC_HOST_TOKEN='h' * 64):
            base, key = vendor_route.target(None, 'google', workspace=here)
        self.assertEqual(key, handed['token'])

        dialled = []

        def capture(request):
            dialled.append(request)
            return httpx.Response(200, json=GEMINI)

        vendor_complete.complete('google', 'gemini-2.5-flash', key, 'hi', base_url=base,
                                 transport=httpx.MockTransport(capture))  # fmt: skip
        (call,) = dialled
        self.reply = lambda r: json_reply(200, GEMINI)
        got = self.http.post(urlsplit(str(call.url)).path, headers=dict(call.headers),
                             content=call.content)  # fmt: skip
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(
            str(self.seen[0].url),
            'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash'
            ':generateContent',
        )


class RefusalsNameTheWorkspace(MemberPassTestCase):
    def test_no_key_names_the_workspace_not_a_project(self):
        row = WorkspaceCredential.objects.get(workspace=self.ws)
        row.extra_provider_keys = {}
        row.save()
        got = self.http.post(
            '/llm/openai/v1/chat/completions',
            headers={'authorization': f'Bearer {self.token}'},
            content=b'{"model": "gpt-5"}',
        )
        self.assertEqual(got.status_code, 400, got.content)
        self.assertEqual(
            got.json()['error']['message'], 'This workspace has no openai key in Varic.'
        )
        self.assertEqual(self.seen, [])

    def test_a_burst_names_the_pass(self):
        with mock.patch.object(llm_limits, 'take', mock.AsyncMock(return_value=3)):
            got = self.messages()
        self.assertEqual(got.status_code, 429)
        self.assertEqual(got.json()['error']['message'], 'Too many model calls for this pass.')
