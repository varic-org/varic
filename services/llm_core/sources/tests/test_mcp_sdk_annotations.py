"""`list_tools` KEEPS the server's tool annotations (GENERAL_CHAT_SPLIT_PLAN D1(iii)).

Run from services/:
    python -m unittest llm_core.sources.tests.test_mcp_sdk_annotations -v

Same fake server as test_mcp_sdk (the real SDK over `httpx.MockTransport`). What is pinned:
a tool the server marks `destructiveHint: true` arrives with that mark still on it, so a
read-only chat can refuse it — the client used to drop annotations on the floor at
`mcp_sdk.py:327-333`. A tool with no annotations carries an EMPTY map, never an invented
"safe": the consumer reads one key and does not have to guess whether absence means
"unknown" or "not sent".
"""

import unittest

from .test_mcp_sdk import _FakeServer, _open, _run, _tool


def _annotated(name, **hints):
    return {**_tool(name), 'annotations': hints}


def _list(*tools):
    async def go():
        server = _FakeServer(tools=list(tools))
        session = await _open(server)
        try:
            return await session.list_tools()
        finally:
            await session.close()

    return {t['name']: t for t in _run(go())}


class AnnotationsSurviveListTools(unittest.TestCase):
    def test_destructive_and_read_only_hints_reach_the_caller(self):
        tools = _list(
            _annotated('delete_issue', destructiveHint=True, readOnlyHint=False),
            _annotated('search', readOnlyHint=True),
        )
        delete = tools['delete_issue'].get('annotations') or {}
        self.assertIs(delete.get('destructiveHint'), True, 'destructiveHint was dropped')
        self.assertIs(delete.get('readOnlyHint'), False)
        search = tools['search'].get('annotations') or {}
        self.assertIs(search.get('readOnlyHint'), True, 'readOnlyHint was dropped')

    def test_a_tool_the_server_did_not_annotate_carries_an_empty_map(self):
        tools = _list(_tool('echo'))
        self.assertIn('annotations', tools['echo'])
        self.assertEqual(tools['echo']['annotations'], {})

    def test_the_canonical_shape_is_otherwise_unchanged(self):
        tools = _list(_annotated('search', readOnlyHint=True))
        self.assertEqual(
            {k: v for k, v in tools['search'].items() if k != 'annotations'},
            {'name': 'search', 'description': 'search tool', 'input_schema': {'type': 'object'}},
        )


if __name__ == '__main__':
    unittest.main()
