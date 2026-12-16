"""`POST /connections/address/reach/` — does the server at an address answer, and with how many tools.

Run:
    SQLITE_LANE_ALL=1 bash infra/scripts/backend_tests_sqlite.sh agentbuilder.tests.test_connection_reach

The dial is the runtime's own `build`; only the server is faked (an `McpSession`-shaped async
fake behind a real `SyncSession`), as `llm_core.sources.tests.test_build` does.
"""

import asyncio
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings, tag

from llm_core.sources.loop_thread import SyncSession
from llm_core.sources.mcp_sdk import SourceDown

from ..api_workflow_reach import reach
from ..fixtures import project_for

BASE = '/api/agent/workflow'


class _Server:
    name = 'server'

    def __init__(self, tools=(), fail=None):
        self._tools = [{'name': t, 'description': '', 'input_schema': {}} for t in tools]
        self.fail = fail

    async def open(self):
        await asyncio.sleep(0)
        if self.fail is not None:
            raise self.fail

    async def list_tools(self):
        return list(self._tools)

    async def call_tool(self, name, args, timeout):
        return '', False

    async def close(self):
        pass


def _dial(server):
    return lambda source, loop: SyncSession(server, loop)


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='inproc')  # the user's own machine: private is fine
class OnThisComputer(TestCase):
    def test_a_server_that_answers_says_how_many_tools_it_has(self):
        server = _Server(('query_logs', 'query_metrics_range', 'query_traces'))
        got = reach('http://10.0.0.5:3140/mcp', dial=_dial(server))
        self.assertEqual(got, {'reached': True, 'tools': 3, 'reason': ''})

    def test_one_that_does_not_carries_the_sessions_own_reason(self):
        server = _Server(fail=SourceDown('connection refused'))
        got = reach('http://10.0.0.5:3140/mcp', dial=_dial(server))
        self.assertEqual(got, {'reached': False, 'tools': 0, 'reason': 'connection refused'})

    def test_something_that_is_not_an_address_is_never_dialled(self):
        dial = mock.Mock()
        got = reach('npx -y cubeapm-mcp', dial=dial)
        self.assertFalse(got['reached'])
        self.assertIn('not an http(s) address', got['reason'])
        dial.assert_not_called()


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='redis')  # a hosted server
class OnAServer(TestCase):
    def test_a_private_address_is_refused_by_the_guard_before_any_dial(self):
        # The same refusal a step would meet (R797): nothing is dialled, the sentence says why.
        dial = mock.Mock()
        got = reach('http://10.0.0.5:3140/mcp', dial=dial)
        self.assertFalse(got['reached'])
        self.assertTrue(got['reason'])
        dial.assert_not_called()


@tag('desktop')
@override_settings(BOX_RPC_TRANSPORT='redis')
class TheRoute(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='asha', password='pw')
        project_for(user, name='p')
        self.client = Client()
        self.client.force_login(user)

    def _post(self, url):
        return self.client.post(f'{BASE}/connections/address/reach/', {'url': url},
                                content_type='application/json')  # fmt: skip

    def test_it_answers_the_reach_for_a_signed_in_member(self):
        got = self._post('http://10.0.0.5:3140/mcp')
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()['reached'], False)
        self.assertTrue(got.json()['reason'])

    def test_it_is_not_open_to_anyone(self):
        self.client.logout()
        self.assertEqual(self._post('http://10.0.0.5:3140/mcp').status_code, 401)
