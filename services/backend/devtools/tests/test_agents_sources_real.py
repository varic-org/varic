"""DB-GATED: an agent's source tools over the REAL wire (R777) -- the box's tool door, the real
`mcp_sdk` client and a real streamable-HTTP server on this machine. One list and one call, both
well inside the box's 110 s.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_sources_real"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

import socket
import threading
import time
from unittest import mock

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from agentbuilder.models import Connection
from devtools.tests.test_cloud_agents import AgentCase, _bearer


def _serve():
    app = FastMCP('issues')

    @app.tool(annotations=ToolAnnotations(readOnlyHint=True))
    def search_issues(query: str) -> str:
        """Find issues."""
        return f'found 2 issues for {query}'

    @app.tool(annotations=ToolAnnotations(destructiveHint=True))
    def update_issue(id: int) -> str:
        """Change an issue."""
        return f'updated {id}'

    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app.streamable_http_app(), port=port, log_level='error'))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return server, f'http://127.0.0.1:{port}/mcp'


class RealSourceTests(AgentCase):
    def test_one_list_and_one_call_over_the_real_client(self):
        server, url = _serve()
        self.addCleanup(setattr, server, 'should_exit', True)
        Connection.objects.create(
            project=self.project, owner=self.user, integration='http', name='Issues',
            public_config={'transport': 'http', 'url': url},
        )  # fmt: skip
        # A server on this machine: only this computer's backend may dial it.
        on_here = mock.patch('devtools.chat_sources.local_box.on_this_computer', return_value=True)
        on_here.start()
        self.addCleanup(on_here.stop)
        self.turn()
        work = self.claim()
        spec = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box)).json()
        self.assertIn('sources', spec['varic_tools'])
        door = f'/api/devtools/host/work/{work}/agent/tools/'

        def call(name, **given):
            started = time.monotonic()
            got = self.post(door, {'tool': name, 'input': given}, **_bearer(self.box)).json()
            self.assertLess(time.monotonic() - started, 110)
            return got

        listed = call('source_tools', source='Issues')['text']
        self.assertIn('search_issues(query: string)', listed)
        self.assertIn(
            'Held back, because Issues is Read only for you and they may change things: update_issue.',
            listed,
        )
        got = call('source_call', source='Issues', tool='search_issues', args={'query': 'boom'})
        self.assertIn('found 2 issues for boom', got['text'])
        for name in ('source_call', 'source_change'):
            got = call(name, source='Issues', tool='update_issue', args={'id': 1})
            self.assertIn('Issues is Read only for you', got['error'])
