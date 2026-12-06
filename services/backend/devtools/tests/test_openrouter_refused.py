"""Where an `openrouter/<vendor>/<model>` id is still refused: on a server where OpenRouter is
not switched on for the surface (`VARIC_HTTP_PROVIDERS` / `VARIC_HTTP_SURFACES`), chat and the
workflow agent step refuse it in words before anything is stored, and no other vendor is sent
the turn: not the prompt, not a key.

The other refusals live beside what they guard: an id that is not one OpenRouter model
(`test_typed_model_ids`, `test_openrouter_ticket_runs`), no OpenRouter key (`test_openrouter_runs`,
`test_setup_openrouter`), a project pinned to it (`test_typed_model_ids`), an agent given the
stored form or a bare name (`test_agents_openrouter`); "Use a model ID…" never offers it
(`apps/frontend/test/model_picker_gateway.test.mjs`).

Run: SQLITE_LANE_ALL=1 infra/scripts/backend_tests_sqlite.sh devtools.tests.test_openrouter_refused
     infra/scripts/backend_tests.sh devtools.tests.test_openrouter_refused"""

import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag

from .. import api  # noqa: F401
from ..factories import mkproject
from ..models import DevToolsConversation, DevToolsMessage, ProjectCredential
from .test_plane_parity import _SHIPPED_HTTP_FLAGS

GATEWAY = 'openrouter/anthropic/claude-sonnet-4.5'
_DARK = {'VARIC_HTTP_PROVIDERS': '', 'VARIC_HTTP_SURFACES': ''}


class _Round:
    text_stream = ['hello']
    stop_reason = 'end_turn'
    usage = None
    content = [SimpleNamespace(type='text', text='hello')]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self


class _Anthropic:
    """The Anthropic client, recording every model it is asked to run."""

    def __init__(self):
        self.models = []
        self.messages = self

    def stream(self, **kw):
        self.models.append(kw.get('model'))
        return _Round()

    create = stream


@tag('desktop')
class WhereOpenRouterIsNotSwitchedOn(TestCase):
    FLAGS = _DARK

    def setUp(self):
        self.user = User.objects.create_user('or-ns', 'or@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, github_repo='o/r')
        cred = ProjectCredential(project=self.project)
        cred.extra_provider_keys = {'openrouter': 'sk-or-held'}
        cred.save()
        self.client.force_login(self.user)
        self.anthropic = _Anthropic()
        for p in (
            patch.dict(os.environ, self.FLAGS),
            patch('devtools.api._resolve_anthropic_key', return_value='sk-ant-held'),
            patch('llm_core.vendor_http.anthropic_client', lambda *_a, **_k: self.anthropic),
        ):
            p.start()
            self.addCleanup(p.stop)

    def chat(self, model):
        res = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=json.dumps({'message': 'what is in the README?', 'model': model}),
            content_type='application/json',
        )
        if res.status_code == 200:
            b''.join(res.streaming_content)
        return res

    def test_chat_with_openrouter_switched_off_refuses_it_before_any_row(self):
        res = self.chat(GATEWAY)
        self.assertEqual(self.anthropic.models, [], 'the turn was sent to Anthropic')
        self.assertEqual(res.status_code, 400, res.content[:300])
        self.assertIn('OpenRouter', res.json()['detail'])
        self.assertFalse(DevToolsConversation.objects.exists())
        self.assertFalse(DevToolsMessage.objects.exists())

    def test_workspace_chat_with_openrouter_switched_off_refuses_it_the_same_way(self):
        res = self.client.post(
            f'/api/devtools/workspaces/{self.project.workspace_id}/chat/stream/',
            data=json.dumps({'message': 'hello', 'model': GATEWAY}),
            content_type='application/json',
        )
        self.assertEqual(self.anthropic.models, [], 'the turn was sent to Anthropic')
        self.assertEqual(res.status_code, 400, res.content[:300])
        self.assertIn('OpenRouter', res.json()['detail'])
        self.assertFalse(DevToolsConversation.objects.exists())

    def test_a_workflow_step_with_openrouter_switched_off_is_refused_saved_and_run(self):
        from ninja.errors import HttpError

        from agentbuilder.api_workflow import _validate_agent_models
        from agentbuilder.schemas import NodeSchema
        from llm_core.providers.base import VendorRefused

        from .. import utility_llm

        node = NodeSchema(id='a', type='agent', position={'x': 0, 'y': 0},
                          config={'label': 'Review', 'cfg': {'model': GATEWAY}})  # fmt: skip
        with self.assertRaises(HttpError) as saved:
            _validate_agent_models([node])
        self.assertIn("OpenRouter, which agent steps can't reach yet", str(saved.exception))
        with self.assertRaises(VendorRefused) as run:  # one saved before the API refused it
            utility_llm.route(self.project, GATEWAY, 'agent')
        self.assertIn("OpenRouter, which agent calls can't reach yet", str(run.exception))


@tag('desktop')
class OnTheHostedServerBeforeItsRecordedRun(WhereOpenRouterIsNotSwitchedOn):
    """The flags the compose files ship: every other vendor lit, OpenRouter not (R272: no run
    is recorded on that plane yet). Chat and the workflow step refuse it exactly as above; the
    pickers are not served the row; a ticket role still takes it (that route is the runner's)."""

    FLAGS = _SHIPPED_HTTP_FLAGS

    def test_the_pickers_are_not_served_the_row_and_ticket_roles_still_are(self):
        from ..api.harnesses import RUNNABLE_RUNTIMES

        res = self.client.get(f'/api/devtools/harnesses/?project_id={self.project.id}')
        self.assertEqual(res.status_code, 200, res.content[:300])
        body = res.json()
        self.assertNotIn('openrouter', body['chat_runtimes'])
        self.assertNotIn('openrouter', body['agent_runtimes'])
        self.assertIn('codex', body['chat_runtimes'])  # the vendors hosted proved stay served
        self.assertIn('openrouter', RUNNABLE_RUNTIMES)

    def test_a_harness_role_on_an_openrouter_model_is_still_saved(self):
        res = self.client.post(
            '/api/devtools/harnesses/',
            data=json.dumps({'name': 'Mine', 'worker_model': GATEWAY, 'review_model': GATEWAY}),
            content_type='application/json',
        )
        self.assertLess(res.status_code, 300, res.content[:300])
