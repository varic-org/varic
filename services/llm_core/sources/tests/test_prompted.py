"""The PROMPTED protocol: the same three catalog calls asked for in TEXT, for a server
that cannot emit a native tool call (GENERAL_CHAT_SPLIT_PLAN §2 "Any model", Phase 2c).

Run from services/:
    python3 -m unittest llm_core.sources.tests.test_prompted -v

Hermetic: a stand-in runtime with the surface the catalog reads. Nothing here dials
anything — the parser and the state machine ARE the feature, and a protocol whose parser
is only exercised through an HTTP route is one nobody can reason about.

WHY THIS EXISTS AT ALL. The smallest self-hosted models — the exact case behind "it should
run on any model, even open weight" — have no tool-calling wire. Before this the catalog
was withdrawn from them SILENTLY: no tools, and nothing said to the model or the person.
Two defects in one, and the silence is the worse of them.
"""

import unittest

from .. import prompted


class _Runtime:
    """The surface `catalog` reads, and nothing else."""

    def __init__(self):
        self.calls = []
        self.noted = []

    def sources(self):
        return [{'name': 'logs', 'description': 'the logs server'}]

    def tools(self):
        return [
            {
                'name': 'logs__search',
                'source': 'logs',
                'description': 'search the logs',
                'input_schema': {
                    'type': 'object',
                    'properties': {'q': {'type': 'string'}},
                    'required': ['q'],
                },
            }
        ]

    def call(self, name, args):
        self.calls.append((name, args))
        return f'{name} answered', False

    def note_protocol(self, name, reason, followed=True):
        self.noted.append((name, reason, followed))


def _fence(body):
    return f'Let me look.\n\n```json\n{body}\n```'


class TheProtocolTextIsTheWholeContract(unittest.TestCase):
    """A model that cannot call a tool learns the three calls from PROSE, so the prose has
    to carry every part of the contract: the names, the shape, and how to stop."""

    def setUp(self):
        self.text = prompted.protocol()

    def test_all_three_calls_are_named(self):
        for name in ('sources', 'source_tools', 'source_call'):
            self.assertIn(name, self.text)

    def test_the_fence_is_shown_as_an_example_not_only_described(self):
        """A model copies a shape far more reliably than it follows a description of one."""
        self.assertIn('```json', self.text)
        self.assertIn('{"call": "sources", "args": {}}', self.text)

    def test_the_way_to_STOP_calling_is_stated(self):
        """Without it a model loops: every reply carries a block, and the person never gets
        an answer. The instruction to answer in plain prose is the loop's only exit."""
        self.assertIn('no fenced', self.text.lower().replace('json block', 'block'))

    def test_the_descriptions_are_the_catalog_s_own(self):
        """ONE wording per tool. A second description of `source_call` written here is how
        the native path and the prompted path end up promising different things."""
        from .. import catalog

        for spec in catalog.catalog_tools(None):
            self.assertIn(spec['description'], self.text)


class AWellFormedBlockIsACall(unittest.TestCase):
    def setUp(self):
        self.runtime = _Runtime()
        self.state = prompted.state()

    def test_a_fenced_call_runs_through_the_catalog_and_comes_back(self):
        out = prompted.follow_up(
            self.runtime,
            _fence(
                '{"call": "source_call", "args": {"source": "logs", "tool": "search", '
                '"args": {"q": "boom"}}}'
            ),
            self.state,
        )
        self.assertEqual(self.runtime.calls, [('logs__search', {'q': 'boom'})])
        self.assertIn('logs__search answered', out)

    def test_nested_objects_survive_the_parser(self):
        """The first parser written here was non-greedy to the first `}`, which truncates
        every `source_call` — the only one of the three that nests."""
        prompted.follow_up(
            self.runtime,
            _fence(
                '{"call": "source_call", "args": {"source": "logs", "tool": "search", '
                '"args": {"q": {"and": ["a", "b"]}}}}'
            ),
            self.state,
        )
        self.assertEqual(self.runtime.calls, [('logs__search', {'q': {'and': ['a', 'b']}})])

    def test_a_bare_object_with_no_fence_is_still_a_call(self):
        """NEVER SILENTLY DROP A CALL THE MODEL ASKED FOR. A small model that forgets the
        fence has still asked; answering its question as though it had said nothing is the
        silence this phase exists to delete."""
        out = prompted.follow_up(self.runtime, '{"call": "sources", "args": {}}', self.state)
        self.assertIn('logs', out)

    def test_an_unknown_call_name_is_answered_not_dropped(self):
        """`catalog.run` already names the three for a model that guessed a fourth. That is
        a RESULT the model reads, not a malformed block, so it must not spend the retry."""
        out = prompted.follow_up(
            self.runtime, _fence('{"call": "query_logs", "args": {}}'), self.state
        )
        self.assertIn('source_call', out)
        self.assertFalse(self.state['corrected'], 'a routed call spent the correction')

    def test_plain_prose_ends_the_turn(self):
        self.assertIsNone(prompted.follow_up(self.runtime, '42 users did.', self.state))

    def test_a_fenced_code_answer_is_not_mistaken_for_a_call(self):
        """A chat about code answers with fences all day. Only a fence whose body is a JSON
        object is a call attempt."""
        self.assertIsNone(prompted.follow_up(self.runtime, '```python\nprint(1)\n```', self.state))


class AMalformedBlockGetsExactlyOneRetry(unittest.TestCase):
    def setUp(self):
        self.runtime = _Runtime()
        self.state = prompted.state()

    def test_the_first_malformed_block_is_corrected(self):
        out = prompted.follow_up(self.runtime, _fence('{"call": "sources"'), self.state)
        self.assertIsNotNone(out)
        self.assertIn('source_call', out)
        self.assertEqual(self.runtime.calls, [])

    def test_the_second_malformed_block_ends_the_turn_and_says_so(self):
        prompted.follow_up(self.runtime, _fence('{"call": "sources"'), self.state)
        out = prompted.follow_up(self.runtime, _fence('{"call": }'), self.state)
        self.assertIsNone(out, 'a second correction was sent')
        self.assertFalse(self.state['followed'])
        self.assertEqual(self.runtime.noted, [(prompted.NAME, prompted.NOT_FOLLOWED, False)])

    def test_a_block_with_no_call_key_is_malformed(self):
        out = prompted.follow_up(self.runtime, _fence('{"tool": "search"}'), self.state)
        self.assertIsNotNone(out)
        self.assertTrue(self.state['corrected'])

    def test_a_correction_then_a_plain_answer_is_not_a_failure(self):
        """The correction TELLS the model it may answer in prose instead. Taking that offer
        is the protocol working, not the protocol failing."""
        prompted.follow_up(self.runtime, _fence('{"call": '), self.state)
        self.assertIsNone(prompted.follow_up(self.runtime, '42 users did.', self.state))
        self.assertTrue(self.state['followed'])


class TheRuntimeCarriesWhichWayTheTurnWent(unittest.TestCase):
    """The account a PERSON reads must distinguish the two paths: the prompted one's
    reliability is different, and somebody reading a number off it deserves to know."""

    def test_note_records_the_protocol_and_the_reason_on_the_runtime(self):
        runtime = _Runtime()
        prompted.note(runtime)
        self.assertEqual(runtime.noted, [(prompted.NAME, prompted.WHY, True)])

    def test_the_reason_says_WHY_not_only_WHAT(self):
        self.assertIn('tool call', prompted.WHY)


if __name__ == '__main__':
    unittest.main()
