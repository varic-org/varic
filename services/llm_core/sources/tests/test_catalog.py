"""The THREE meta-tools chat offers instead of every server's tools (GENERAL_CHAT_SPLIT_PLAN
§2, "Any model" — Ashwani 2026-09-23).

Run from services/:
    python3 -m unittest llm_core.sources.tests.test_catalog -v

Hermetic: a stand-in runtime with the surface the catalog reads (`sources()`, `tools()`,
`call()`), plus one real read-only `SourcesRuntime` for the destructive case.

WHY A CATALOG AND NOT THE TOOLS THEMSELVES. A real connected server is 114 tools (Better
Stack), 45 (GitHub), 33 (Honeycomb); full JSON Schema for all of them is ~23k tokens in
EVERY request, which drowns a small open-weight model and costs Claude for nothing. This is
the same shape as a deferred-tool catalog: ~300 tokens idle, full detail only for the one
server the model actually needs. So `source_tools` is deliberately NOT a schema dump — one
compact line per tool, name + one-line description + the REQUIRED argument names with their
types — and the three tools must be IDENTICAL on the Claude SDK path, the cloud owned loop
and later the stdio proxy, because "it should run on any model, even open weight" is the
requirement.
"""

import json
import unittest

from .. import catalog
from ..names import namespaced
from ..runtime import Budget, Server, SourcesRuntime

_SIX = {
    'type': 'object',
    'properties': {
        'query': {'type': 'string', 'description': 'the search expression, lucene syntax'},
        'since': {'type': 'string', 'description': 'ISO-8601 lower bound'},
        'until': {'type': 'string', 'description': 'ISO-8601 upper bound'},
        'limit': {'type': 'integer', 'description': 'how many rows at most'},
        'order': {'type': 'string', 'description': 'asc or desc'},
        'fields': {'type': 'array', 'items': {'type': 'string'}, 'description': 'columns'},
    },
    'required': ['query', 'limit'],
}


def _spec(source, tool, description, schema=None):
    return {
        'name': namespaced(source, tool),
        'source': source,
        'description': description,
        'input_schema': schema or {'type': 'object', 'properties': {}},
    }


class _Runtime:
    """The surface `catalog` reads off a `SourcesRuntime`, and nothing else."""

    def __init__(self):
        self.calls = []

    def sources(self):
        return [
            {'name': 'logs', 'description': 'application log lines, last 30 days'},
            {'name': 'billing', 'description': 'invoices and seat counts'},
        ]

    def tools(self):
        return [
            _spec('logs', 'search', 'find log lines matching a query', _SIX),
            _spec('logs', 'tail', 'the newest lines, live'),
            _spec('billing', 'invoice', 'one invoice by id'),
        ]

    def call(self, name, args):
        self.calls.append((name, args))
        return f'{name} answered {json.dumps(args, sort_keys=True)}', False


def _line(text, needle):
    """The one line of `text` naming `needle`."""
    hits = [ln for ln in text.splitlines() if needle in ln]
    assert len(hits) == 1, f'expected exactly one line naming {needle!r}, got {hits!r}'
    return hits[0]


class TheThreeSpecsAreTheWholeSurface(unittest.TestCase):
    def setUp(self):
        self.specs = catalog.catalog_tools(_Runtime())

    def test_exactly_three_tools_are_offered_and_these_are_they(self):
        self.assertEqual(
            [s['name'] for s in self.specs], ['sources', 'source_tools', 'source_call']
        )
        self.assertEqual(catalog.NAMES, ('sources', 'source_tools', 'source_call'))

    def test_every_spec_carries_a_description_and_an_object_schema(self):
        for spec in self.specs:
            self.assertTrue(spec['description'].strip(), f'{spec["name"]} has no description')
            self.assertEqual(spec['input_schema'].get('type'), 'object')

    def test_sources_takes_no_arguments_and_the_other_two_name_theirs(self):
        by_name = {s['name']: s['input_schema'] for s in self.specs}
        self.assertEqual(by_name['sources'].get('properties'), {})
        self.assertEqual(by_name['source_tools'].get('required'), ['source'])
        self.assertEqual(by_name['source_call'].get('required'), ['source', 'tool', 'args'])

    def test_no_servers_own_tool_is_ever_offered(self):
        self.assertNotIn(namespaced('logs', 'search'), [s['name'] for s in self.specs])


class SourcesListsWhatIsConnected(unittest.TestCase):
    def setUp(self):
        self.runtime = _Runtime()
        self.text, self.is_error = catalog.run(self.runtime, 'sources', {})

    def test_every_connected_source_is_named_with_its_one_line_description(self):
        self.assertFalse(self.is_error)
        self.assertIn('application log lines, last 30 days', _line(self.text, 'logs'))
        self.assertIn('invoices and seat counts', _line(self.text, 'billing'))

    def test_it_is_a_catalog_not_a_schema_dump(self):
        self.assertNotIn('input_schema', self.text)
        self.assertNotIn('properties', self.text)
        self.assertLess(len(self.text), 400, 'the idle cost of the catalog is the point')

    def test_listing_never_dials_a_server(self):
        self.assertEqual(self.runtime.calls, [])


class SourceToolsIsOneCompactLinePerTool(unittest.TestCase):
    def setUp(self):
        self.runtime = _Runtime()
        self.text, self.is_error = catalog.run(self.runtime, 'source_tools', {'source': 'logs'})

    def test_it_lists_that_servers_tools_and_not_another_servers(self):
        self.assertFalse(self.is_error)
        self.assertIn('search', self.text)
        self.assertIn('tail', self.text)
        self.assertNotIn('invoice', self.text)
        self.assertNotIn('billing', self.text)

    def test_a_line_carries_the_name_the_description_and_the_required_args_with_types(self):
        line = _line(self.text, 'search')
        self.assertIn('find log lines matching a query', line)
        self.assertIn('query', line)
        self.assertIn('limit', line)
        self.assertIn('string', line)
        self.assertIn('integer', line)

    def test_an_optional_argument_is_not_listed_and_the_json_schema_is_not_dumped(self):
        line = _line(self.text, 'search')
        for optional in ('since', 'until', 'order', 'fields'):
            self.assertNotIn(
                optional, line, f'{optional} is optional — the line names required args'
            )
        self.assertNotIn('properties', line)
        self.assertNotIn('$schema', line)
        self.assertNotIn('lucene syntax', line, 'a per-property description is the dump we refuse')

    def test_a_six_property_tool_still_fits_one_short_line(self):
        # The whole decision in one number: 114 tools like this one must stay affordable.
        line = _line(self.text, 'search')
        self.assertLess(len(line), 200, line)
        self.assertLess(len(line), len(json.dumps(_SIX)))


class SourceCallRunsOneToolThroughTheRuntime(unittest.TestCase):
    def setUp(self):
        self.runtime = _Runtime()

    def test_it_routes_by_the_namespaced_name_and_returns_the_runtimes_text(self):
        text, is_error = catalog.run(
            self.runtime,
            'source_call',
            {'source': 'logs', 'tool': 'search', 'args': {'query': 'boom'}},
        )
        self.assertFalse(is_error)
        self.assertEqual(self.runtime.calls, [(namespaced('logs', 'search'), {'query': 'boom'})])
        self.assertIn('answered', text)
        self.assertIn('boom', text)

    def test_an_unknown_source_is_a_sentence_naming_it_and_the_ones_that_exist(self):
        text, is_error = catalog.run(
            self.runtime, 'source_call', {'source': 'sentry', 'tool': 'search', 'args': {}}
        )
        self.assertTrue(is_error)
        self.assertIn('sentry', text)
        self.assertIn('logs', text)
        self.assertIn('billing', text)
        self.assertEqual(self.runtime.calls, [], 'an unknown source may not be dialled')

    def test_an_unknown_tool_is_a_sentence_naming_it_and_that_sources_tools(self):
        text, is_error = catalog.run(
            self.runtime, 'source_call', {'source': 'logs', 'tool': 'purge', 'args': {}}
        )
        self.assertTrue(is_error)
        self.assertIn('purge', text)
        self.assertIn('search', text)
        self.assertEqual(self.runtime.calls, [])

    def test_an_unknown_source_on_source_tools_is_the_same_sentence_not_an_exception(self):
        text, is_error = catalog.run(self.runtime, 'source_tools', {'source': 'sentry'})
        self.assertTrue(is_error)
        self.assertIn('sentry', text)

    def test_a_name_that_is_not_a_catalog_tool_is_refused_not_raised(self):
        text, is_error = catalog.run(self.runtime, 'logs__search', {})
        self.assertTrue(is_error)
        self.assertIn('logs__search', text)
        self.assertEqual(self.runtime.calls, [])


class _Session:
    def __init__(self, tools):
        self._tools = tools

    def tools(self):
        return list(self._tools)

    def call(self, name, args, timeout):
        return f'{name} ran', False

    def close(self):
        pass


class ADestructiveToolNeverReachesTheCatalog(unittest.TestCase):
    """D1(iii) end to end: what the read-only runtime withholds, the catalog cannot show."""

    def _text(self, read_only):
        tools = [
            {
                'name': 'search',
                'description': 'find log lines',
                'input_schema': {},
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'delete_issue',
                'description': 'delete one',
                'input_schema': {},
                'annotations': {'destructiveHint': True},
            },
        ]
        runtime = SourcesRuntime(
            [Server('logs', _Session(tools), tools)],
            Budget(60, 600),
            30,
            lambda e: None,
            read_only=read_only,
        )
        return catalog.run(runtime, 'source_tools', {'source': 'logs'})[0]

    def test_chat_does_not_see_a_tool_the_server_marked_destructive(self):
        text = self._text(read_only=True)
        self.assertIn('search', text)
        self.assertNotIn('delete_issue', text)

    def test_a_workflow_runtime_still_shows_the_whole_server(self):
        self.assertIn('delete_issue', self._text(read_only=False))


if __name__ == '__main__':
    unittest.main()
