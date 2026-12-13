"""An agent's tool call may dial one of its sources (R777), so it waits 110 s: under the 120 s
nginx gives `/api/`.

Run from services/:
    python -m unittest host_agent.tests.test_client_timeout -v
"""

import unittest

from host_agent import client


class _Answer:
    status_code = 200
    content = b'{"text": "ok"}'

    def json(self):
        return {'text': 'ok'}


class _Session:
    def __init__(self):
        self.timeouts = []

    def request(self, *a, timeout=None, **kw):
        self.timeouts.append(timeout)
        return _Answer()


class _Cfg:
    base = 'https://varic.example/api/devtools'
    url = 'https://varic.example'
    token = 'vbh_secret_token'


class AgentToolTimeout(unittest.TestCase):
    def test_an_agent_tool_waits_110_s(self):
        http = _Session()
        client.Client(_Cfg(), session=http).agent_tool(1, 'mcp__varic__source_call', {})
        self.assertEqual(http.timeouts, [110])


if __name__ == '__main__':
    unittest.main()
