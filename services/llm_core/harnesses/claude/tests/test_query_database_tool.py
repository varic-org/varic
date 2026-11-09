"""`query_database` is in a chat turn's DEFAULT allowlist and registered on the catalog
server (GENERAL_CHAT_SPLIT_PLAN Phase 3, D2a — R410 proposal).

Run from services/:
    python -m unittest llm_core.harnesses.claude.tests.test_query_database_tool -v

Same stand-ins as test_toolset. The allowlist is the single authority on what a turn may
call and the registration is DERIVED from it (permissions.allowed_tools' docstring), so
both halves are pinned: the gate lets the call through, and a default turn's catalog
server carries the body. The tool's own behaviour is `integrations.database.tests.
test_chat_tool`; this is the door.
"""

import unittest

from ..permissions import _MCP_SERVER_NAME, allowed_tools, evaluate_pretooluse
from .test_toolset import _register

QUERY = f'mcp__{_MCP_SERVER_NAME}__query_database'


class TheChatDefault(unittest.TestCase):
    def test_query_database_is_in_the_default_allowlist(self):
        self.assertIn(QUERY, allowed_tools())

    def test_the_gate_lets_a_chat_turn_call_it(self):
        decision = evaluate_pretooluse(QUERY, {'count': 0}, 40, 'cap')
        self.assertTrue(decision.allow, decision.reason)
        self.assertEqual(decision.status_name, 'query_database')

    def test_a_default_turn_registers_it_on_the_catalog_server(self):
        servers, allowed, _names = _register()
        self.assertIn('query_database', [t.name for t in servers[_MCP_SERVER_NAME]['tools']])
        self.assertIn(QUERY, allowed)


if __name__ == '__main__':
    unittest.main()
