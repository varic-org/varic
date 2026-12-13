"""A READ-ONLY runtime refuses the tools a server itself marks destructive (D1(iii)).

Run from services/:
    python -m unittest llm_core.sources.tests.test_runtime_read_only -v

Hermetic (same fake-session shape as test_runtime). The one sentence added to the
whole-server invariant is "chat may skip tools a server itself marks destructive", and this
is what that sentence means on the wire: built with `read_only=True`, the runtime does not
OFFER a `destructiveHint: true` tool, refuses a call to it without touching the server,
reports the refusal once by name, and hands the refusals to `facts.brief` so the model —
and the person reading the answer — can see what was withheld. A workflow runtime (the
default) keeps the whole server, byte for byte.
"""

import unittest

from .. import catalog
from ..facts import brief
from ..mcp_sdk import SourceLimited
from ..names import namespaced
from ..runtime import Budget, Server, SourcesRuntime, read_only, wire_spec


class _Emit:
    def __init__(self):
        self.events = []

    def __call__(self, event):
        self.events.append(event)

    def of(self, kind):
        return [e for e in self.events if e['kind'] == kind]


class _Session:
    def __init__(self, name, tools):
        self.name = name
        self._tools = tools
        self.calls = []
        self.closed = False

    def tools(self):
        return list(self._tools)

    def call(self, name, args, timeout):
        self.calls.append((name, args))
        return f'{name} ran', False

    def close(self):
        self.closed = True


def _spec(name, **hints):
    return {
        'name': name,
        'description': '',
        'input_schema': {'type': 'object'},
        'annotations': hints,
    }


SEARCH, DELETE, UNMARKED = (namespaced('logs', t) for t in ('search', 'delete_issue', 'unmarked'))


def _runtime(session, emit, **kw):
    return SourcesRuntime(
        [Server(session.name, session, session.tools())], Budget(60, 600), 30, emit, **kw
    )


class ChatRefusesDestructiveTools(unittest.TestCase):
    def setUp(self):
        self.emit = _Emit()
        self.session = _Session(
            'logs',
            [
                _spec('search', readOnlyHint=True),
                _spec('delete_issue', destructiveHint=True),
                _spec('unmarked'),
            ],
        )

    def test_a_destructive_tool_is_not_offered(self):
        runtime = _runtime(self.session, self.emit, read_only=True)
        self.assertEqual([t['name'] for t in runtime.tools()], [SEARCH, UNMARKED])

    def test_a_call_to_it_is_refused_before_the_server_is_asked(self):
        runtime = _runtime(self.session, self.emit, read_only=True)
        text, is_error = runtime.call(DELETE, {'id': 7})
        self.assertTrue(is_error)
        self.assertIn('destructive', text.lower())
        self.assertEqual(self.session.calls, [])

    def test_the_refusal_is_reported_once_and_names_the_tool(self):
        runtime = _runtime(self.session, self.emit, read_only=True)
        runtime.tools()
        runtime.tools()
        rows = self.emit.of('tools_withdrawn')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['tools'], [DELETE])
        self.assertIn('destructive', rows[0]['note'].lower())

    def test_the_refusal_lands_in_the_brief(self):
        runtime = _runtime(self.session, self.emit, read_only=True)
        refused = runtime.refused()
        self.assertEqual([r['name'] for r in refused], [DELETE])
        text = brief([{'name': 'logs'}], [], refused=refused)
        self.assertIn(DELETE, text)
        self.assertIn('destructive', text.lower())

    def test_a_workflow_runtime_keeps_the_whole_server(self):
        runtime = _runtime(self.session, self.emit, read_only=False)
        self.assertEqual([t['name'] for t in runtime.tools()], [SEARCH, DELETE, UNMARKED])
        self.assertEqual(runtime.refused(), [])
        self.assertEqual(self.emit.of('tools_withdrawn'), [])


class AnAgentsPolicy(unittest.TestCase):
    """An agent's source (R777) passes its own `withhold` and `mark`; the catalog renders both."""

    def setUp(self):
        self.emit = _Emit()
        self.session = _Session(
            'logs',
            [_spec('search', readOnlyHint=True), _spec('delete_issue', destructiveHint=True),
             _spec('unmarked')],
        )  # fmt: skip

    def test_withhold_takes_what_it_names_and_the_note_says_why(self):
        runtime = _runtime(self.session, self.emit, read_only=True,
                           withhold=lambda s: None if read_only(s) else 'held')  # fmt: skip
        self.assertEqual([t['name'] for t in runtime.tools()], [SEARCH])
        self.assertEqual(self.emit.of('tools_withdrawn')[0]['note'], 'not offered: held')

    def test_mark_rides_the_catalog_line_and_never_the_wire(self):
        runtime = _runtime(self.session, self.emit, read_only=True, withhold=lambda s: None,
                           mark=lambda s: None if read_only(s) else 'changes things')  # fmt: skip
        text, _ = catalog.run(runtime, 'source_tools', {'source': 'logs'})
        self.assertIn('search()\n', text + '\n')
        self.assertIn('delete_issue() — changes things', text)
        self.assertIn('unmarked() — changes things', text)
        self.assertTrue(all('mark' not in wire_spec(t) for t in runtime.tools()))


class ALimitedServer(unittest.TestCase):
    def limited(self, **kw):
        session = _Session('logs', [_spec('search', readOnlyHint=True)])
        session.call = lambda *a: (_ for _ in ()).throw(SourceLimited('answered HTTP 429', 7))
        return _runtime(session, _Emit(), read_only=True, **kw)

    def test_chat_drops_a_429_as_it_always_has(self):
        runtime = self.limited()
        self.assertEqual(runtime.call(SEARCH, {}), ('logs answered HTTP 429', True))
        self.assertEqual(runtime.names(), [])
        self.assertEqual(runtime.unreached(), [{'name': 'logs', 'reason': 'answered HTTP 429'}])
        self.assertIsNone(runtime.limited('logs'))

    def test_an_agents_429_is_answered_and_the_server_is_not_dropped(self):
        runtime = self.limited(limits=True)
        text, is_error = runtime.call(SEARCH, {})
        self.assertEqual((text, is_error), ('logs answered HTTP 429', True))
        self.assertEqual(runtime.limited('logs').retry_after, 7)
        self.assertEqual(runtime.names(), ['logs'])
        self.assertEqual(runtime.unreached(), [])


if __name__ == '__main__':
    unittest.main()
